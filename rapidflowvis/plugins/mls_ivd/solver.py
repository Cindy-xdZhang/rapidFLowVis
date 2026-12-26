"""IVD-guided moving least squares in 3D. Arrays are z,y,x, components x,y,z."""
import ctypes as ct
from dataclasses import dataclass, replace
from functools import lru_cache
import os
from pathlib import Path
from threading import Lock

import numpy as np
from scipy.ndimage import map_coordinates

from rapidflowvis.deviation import deviation
from rapidflowvis.observer_service import sources
from rapidflowvis.reference import digest, inputs, skew, stencil

BUILD = Path(__file__).resolve().parents[3]/'tmp'/'mls_ivd'
LIB = BUILD/('mls_ivd.dll' if os.name=='nt' else 'libmls_ivd.so')
CALLBACK = ct.CFUNCTYPE(None,ct.c_int)


@dataclass(frozen=True)
class Settings:
    radius: int = 3
    samples: int = 0
    seed: int = 17
    weight: float = 1.
    gain: float = 1.
    ridge: float = .001
    normalize: bool = True

    @property
    def population(self):
        return (2*self.radius+1)**3


def parse(data):
    if isinstance(data,Settings):
        return data
    if data is None:
        data = {}
    if not isinstance(data,dict) or data.keys()-Settings.__dataclass_fields__.keys():
        raise ValueError('无效的 MLS 参数')
    s = Settings(**data)
    if type(s.radius)!=int or not 1<=s.radius<=15:
        raise ValueError('MLS 搜索半径应为 1–15 的整数')
    if type(s.samples)!=int or s.samples not in (0,33,65,129,257,513,1025):
        raise ValueError('无效的 MLS 采样数量')
    if type(s.seed)!=int or not 0<=s.seed<=2147483647 or type(s.normalize)!=bool:
        raise ValueError('无效的 MLS 随机种子或尺度选项')
    for v in (s.weight,s.gain,s.ridge):
        if type(v) not in (int,float) or not 0<=v<=1.e8:
            raise ValueError('权重衰减、IVD 增益和正则项需在 0 到 1e8 之间')
    return replace(s,weight=float(s.weight),gain=float(s.gain),ridge=float(s.ridge))


@lru_cache(maxsize=24)
def offsets(s):
    # Pair opposite offsets. A larger sample count extends the exact same draw.
    r = s.radius
    cube = np.indices((2*r+1,)*3,dtype=np.int32).reshape(3,-1).T-r
    pairs = np.random.default_rng(s.seed).permutation(cube[:len(cube)//2])
    delta = np.empty((s.population,3),np.int32)
    delta[0] = 0
    delta[1::2],delta[2::2] = pairs,-pairs
    delta.flags.writeable = False
    return delta[:s.samples or s.population]


@dataclass
class Frame:
    v: np.ndarray
    vt: np.ndarray
    guide: np.ndarray
    bounds: np.ndarray
    spacing: np.ndarray
    spread: float

    def scales(self,s):
        if not s.normalize:
            return s.gain,s.weight
        length = s.radius*min(self.spacing)
        gain = s.gain*length/self.spread if self.spread>0 else 0.
        return gain,s.weight/(length*length)

    def check(self,s,delta):
        gain,weight = self.scales(s)
        if not np.isfinite([gain,weight]).all():
            raise ValueError('网格尺度或 MLS 权重超出数值范围')
        if gain and weight:
            steps = np.linalg.norm(delta*self.spacing,axis=1)*4/min(self.spacing)
            if steps.sum()>8.e6 or steps.max()>100000:
                raise ValueError('网格各向异性过大，请减少采样或缩小半径')


def prepare(raw,i):
    data,_,dt = inputs(raw,i)
    if dt:
        np.subtract(data[2],data[0],out=data[0])
        data[0] /= 2*dt
    # Release the extra temporal slice before evaluating vorticity.
    data.resize((2,*data.shape[1:]),refcheck=False)
    guide = np.ascontiguousarray(deviation(raw,i),dtype='f4')
    if (guide.shape!=data.shape[1:-1] or not np.isfinite(guide).all()
            or not np.isfinite(data[0]).all() or guide.size>2147483647):
        raise ValueError('IVD 或时间差分无效，或网格过大')
    # Bounded deterministic estimate of the IVD range, independent of display.
    subset = guide.ravel()[::max(1,guide.size//200000)]
    spread = float(np.ptp(np.percentile(subset,[5,95])))
    if spread==0:
        spread = float(np.ptp(guide))
    return Frame(data[1],data[0],guide,np.ascontiguousarray(raw.bounds,dtype='f8'),
                 np.asarray(raw.spacing,dtype=float),spread)


def weights(frame,s,centers,delta):
    """Return valid pairs, their physical lengths and uncorrected MLS weights."""
    shape = frame.guide.shape[::-1]
    xyz = centers[:,None,:]+delta
    row,col = np.nonzero(((xyz>=0)&(xyz<shape)).all(axis=2))
    xyz = xyz[row,col]
    d = delta[col]
    length = np.linalg.norm(d*frame.spacing,axis=1)
    gain,decay = frame.scales(s)
    distance = length
    if gain and decay:
        # Arc length of the *lifted segment*. A high intervening ridge matters
        # even when the IVD at both endpoints is identical.
        start = centers[row]
        prev = frame.guide[tuple(start.T[::-1])].astype(float)
        distance = np.zeros_like(length)
        h = min(frame.spacing)/4
        for j in range(int(np.ceil(length.max()/h))):
            k = np.flatnonzero(length>j*h)
            end = np.minimum(length[k],(j+1)*h)
            q = start[k]+d[k]*(end/length[k])[:,None]
            val = map_coordinates(frame.guide,q.T[::-1],order=1,mode='nearest',output=float)
            distance[k] += np.hypot(end-j*h,gain*(val-prev[k]))
            prev[k] = val
    return row,col,xyz,length,np.exp(-decay*distance**2)


def portable(frame,s,delta,ids,out,progress):
    shape = frame.guide.shape
    steps = frame.spacing
    base = frame.bounds[:,0]
    block = max(1,12000//len(delta))
    for first in range(0,len(out),block):
        last = min(len(out),first+block)
        ii = ids[first:last] if ids is not None else np.arange(first,last)
        centers = np.column_stack(np.unravel_index(ii,shape)[::-1])
        row,col,xyz,_,w = weights(frame,s,centers,delta)
        w[col!=0] *= (s.population-1)/(len(delta)-1)
        at = tuple(xyz.T[::-1])
        J = np.empty((len(row),3,3))
        for axis in range(3):
            lo,hi = xyz.copy(),xyz.copy()
            lo[:,axis] = np.maximum(0,xyz[:,axis]-1)
            hi[:,axis] = np.minimum(shape[2-axis]-1,xyz[:,axis]+1)
            size = (hi[:,axis]-lo[:,axis])*steps[axis]
            J[:,:,axis] = (frame.v[tuple(hi.T[::-1])].astype(float)-
                           frame.v[tuple(lo.T[::-1])])/size[:,None]
        X = skew(base+xyz*steps)
        A = np.concatenate((skew(frame.v[at])-J@X,J,X,np.broadcast_to(-np.eye(3),J.shape)),axis=2)
        # All centers include the origin. Valid pairs remain grouped by row.
        begin = np.flatnonzero(col==0)
        At = A.transpose(0,2,1)*w[:,None,None]
        lhs = np.add.reduceat(At@A,begin,axis=0)
        rhs = -np.add.reduceat(At@frame.vt[at][...,None],begin,axis=0)
        lhs += s.ridge*np.eye(12)
        try:
            if not s.ridge:
                raise np.linalg.LinAlgError
            q = np.linalg.solve(lhs,rhs)
        except np.linalg.LinAlgError:
            q = np.linalg.pinv(lhs,hermitian=True)@rhs
        u = np.cross(q[:,:3,0],base+centers*steps)+q[:,3:6,0]
        out[first:last] = frame.v.reshape(-1,3)[ii]-u
        progress(last)


@lru_cache(maxsize=2)
def binding(path):
    f = ct.CDLL(str(path)).rapid_mls_ivd
    def ptr(dtype):
        return np.ctypeslib.ndpointer(dtype=dtype,flags='C_CONTIGUOUS')
    a,b,i,d = ptr('f4'),ptr('f8'),ct.c_int,ct.c_double
    f.argtypes = [a,a,a,i,i,i,b,ptr('i4'),i,i,d,d,d,ct.c_void_p,i,i,a,CALLBACK]
    f.restype = i
    return f


class Solver:
    def __init__(self,host):
        self.threads = max(1,min(int(host.config.get('compute_threads',6)),os.cpu_count() or 1))
        self.path = host.path('mls_library') or LIB
        self.engine = host.config.get('mls_engine','auto')
        if self.engine=='auto':
            self.engine = 'native' if self.path.is_file() else 'numpy'
        if self.engine not in ('native','numpy'):
            raise ValueError('mls_engine 应为 auto、native 或 numpy')
        if self.engine=='native' and not self.path.is_file():
            raise ValueError('请构建原生 MLS 求解器或选择 numpy')
        self.identity = digest(Path(__file__))
        if self.engine=='native':
            self.identity += digest(self.path)
        self.lock = Lock()
        self.latest = None

    def frame(self,raw,i):
        key = raw,i,sources(raw,stencil(raw.times,i)[0])
        with self.lock:
            if not self.latest or self.latest[0]!=key:
                self.latest = None
                self.latest = key,prepare(raw,i)
            return self.latest[1]

    def solve(self,frame,s,ids=None,progress=lambda n: None):
        delta = offsets(s)
        frame.check(s,delta)
        shape = frame.guide.shape
        pointer = None
        if ids is not None:
            ids = np.ascontiguousarray(ids,dtype=np.int64).ravel()
            if len(ids)==0:
                return np.empty((0,3),dtype='f4')
            if ids.min()<0 or ids.max()>=frame.guide.size:
                raise ValueError('MLS 网格点索引超出范围')
            pointer = ids.ctypes.data_as(ct.c_void_p)
        out = np.empty((len(ids) if ids is not None else frame.guide.size,3),dtype='f4')
        if self.engine=='native':
            code = binding(self.path)(frame.v,frame.vt,frame.guide,*shape[::-1],frame.bounds,
                    delta,len(delta),s.population,*frame.scales(s),s.ridge,pointer,len(out),
                    self.threads,out,CALLBACK(progress))
            if code:
                raise ValueError(f'MLS 原生计算失败，返回码 {code}')
        else:
            portable(frame,s,delta,ids,out,progress)
        if not np.isfinite(out).all():
            raise ValueError('MLS 输出含非有限值，请检查速度或正则项')
        return out if ids is not None else out.reshape(*shape,3)

    def run(self,raw,i,s,progress):
        frame = self.frame(raw,i)
        result = self.solve(frame,s,progress=lambda n:progress(n/(raw.shape[1]*raw.shape[2])))
        return result,self.threads if self.engine=='native' else 1
