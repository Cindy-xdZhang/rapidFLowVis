"""GGT17 Objective. Native rolling volume tables with a NumPy fallback."""
from functools import lru_cache
from pathlib import Path
import ctypes as ct
import os

import numpy as np

from rapidflowvis.reference import digest, inputs, skew, stencil

BUILD = Path(__file__).resolve().parents[3] / 'tmp' / 'ggt17'
LIB = BUILD / ('ggt17.dll' if os.name == 'nt' else 'libggt17.so')
CALLBACK = ct.CFUNCTYPE(None, ct.c_int)
FLOAT = np.ctypeslib.ndpointer(dtype=np.float32, flags='C_CONTIGUOUS')
DOUBLE = np.ctypeslib.ndpointer(dtype=np.float64, flags='C_CONTIGUOUS')
INT = ct.c_int


@lru_cache(maxsize=4)
def binding(path, frozen):
    lib = ct.CDLL(str(path))
    d = ct.c_double
    fn = lib.task6_cpp_reference if frozen else lib.rapid_ggt17
    fn.argtypes = ([FLOAT,INT,INT,INT,DOUBLE,DOUBLE,d,d,INT,INT,INT,FLOAT] if frozen else
                   [FLOAT,INT,INT,INT,DOUBLE,d,d,INT,INT,FLOAT,CALLBACK])
    fn.restype = INT
    return fn


class Solver:
    def __init__(self, host):
        self.threads = max(1,min(int(host.config.get('compute_threads',6)),os.cpu_count() or 1))
        self.engine = host.config.get('ggt17_engine','auto')
        self.path = host.path('ggt17_library') or LIB
        self.frozen = host.path('observer_library')
        self.expected = host.config.get('observer_sha256')
        if self.engine not in ('auto','native','numpy','frozen'):
            raise ValueError('ggt17_engine 应为 auto、native、numpy 或 frozen')

    def select(self, scheme):
        engine = self.engine
        if engine == 'auto':
            if self.path.is_file():
                engine = 'native'
            elif self.frozen and self.expected and self.frozen.is_file() and scheme == 'centered':
                engine = 'frozen'
            else:
                engine = 'numpy'
        if engine == 'frozen' and scheme != 'centered':
            engine = 'numpy'
        return engine

    @lru_cache(maxsize=3)
    def identity(self, engine):
        if engine == 'numpy':
            return digest(Path(__file__))
        if engine == 'native':
            if not self.path.is_file():
                raise ValueError('找不到 ggt17_library，请构建原生求解器或选择 numpy')
            return digest(self.path)
        if not self.frozen or not self.expected or digest(self.frozen)!=self.expected:
            raise ValueError('请检查 observer_library 和 observer_sha256')
        return self.expected

    def run(self, raw, i, radius, progress):
        engine = self.select(stencil(raw.times,i)[1])
        self.identity(engine)
        data,t0,dt = inputs(raw,i)
        bounds = np.ascontiguousarray(raw.bounds,dtype=np.float64)
        nx,ny,nz = raw.shape
        threads = self.threads
        if engine == 'numpy':
            return portable(data,bounds,radius,progress,dt),1
        out = np.zeros(data.shape[1:],dtype='f4')
        if engine == 'frozen':
            # The upstream binary writes a packed validity mask across z planes.
            if nx*ny%64: threads=1
            code = binding(self.frozen,True)(data,nx,ny,nz,bounds[:,0].copy(),bounds[:,1].copy(),
                                             t0,dt,radius,1,threads,out)
        else:
            code = binding(self.path,False)(data,nx,ny,nz,bounds,t0,dt,radius,threads,out,CALLBACK(progress))
        if code or not np.isfinite(out).all():
            raise ValueError(f'GGT17 计算失败，返回码 {code}，请检查输入与可用内存')
        return out,threads


def _prefix(plane, valid, axis):
    if valid.all():
        np.cumsum(plane,axis=axis,out=plane)
        return
    a,m = plane.swapaxes(axis,0),valid.swapaxes(axis,0)
    for j in range(1,len(a)):
        a[j] += a[j-1]*m[j-1,...,None]


def portable(data,bounds,radius,progress,dt):
    """Same 12 unknowns and SAT stencil, using a rank-aware NumPy solve."""
    v = data[1]
    nz,ny,nx = v.shape[:3]
    steps = (bounds[:,1]-bounds[:,0])/(np.array([nx,ny,nz])-1)
    axes = [np.linspace(*b,n,dtype='f') for b,n in zip(bounds,(nx,ny,nz))]
    pos = np.empty((nz,ny,3),dtype='f')
    pos[...,1],pos[...,2] = np.meshgrid(axes[1],axes[2])
    m = min(2*radius+1,nx)
    masks = np.empty((m,nz,ny),dtype=bool)
    table = np.empty((m,nz,ny,90),dtype=np.float64)
    running = np.zeros((nz,ny,90))
    previous = np.zeros((nz,ny),dtype=bool)
    result = np.zeros_like(v)
    row,col = np.triu_indices(12)
    l,h = np.maximum(np.arange(nz)-radius,0)[:,None],np.minimum(np.arange(nz)+radius,nz-1)[:,None]
    a,b = np.maximum(np.arange(ny)-radius,0),np.minimum(np.arange(ny)+radius,ny-1)
    for x in range(nx+radius):
        if x<nx:
            pos[...,0] = axes[0][x]
            vx = v[:,:,x]
            left,right = max(0,x-1),min(x+1,nx-1)
            J = np.stack([(v[:,:,right]-v[:,:,left])/((right-left)*steps[0]),
                          np.gradient(vx,steps[1],axis=1),np.gradient(vx,steps[2],axis=0)],axis=-1).astype('f')
            X = skew(pos)
            M = np.concatenate((skew(vx)-J@X,J,X,np.broadcast_to(-np.eye(3),J.shape)),axis=-1)
            vt = (data[2,:,:,x]-data[0,:,:,x])/(2*dt) if dt else data[0,:,:,x]
            valid = np.max(np.abs(vx),axis=-1)>1.e-5
            masks[x%m] = valid
            running[~previous] = 0
            MT = M.swapaxes(-1,-2)
            running[...,:78] += (MT@M)[...,row,col]*valid[...,None]
            running[...,78:] += (MT@vt[...,None])[...,0]*valid[...,None]
            previous = valid
            plane = table[x%m]
            plane[:] = running
            _prefix(plane,valid,1)
            _prefix(plane,valid,0)
        i = x-radius
        if i<0: continue
        hi,lo = table[min(x,nx-1)%m],table[max(i-radius,0)%m]
        s = hi[h,b]-hi[l,b]-hi[h,a]-lo[h,b]+lo[h,a]+lo[l,b]+hi[l,a]-lo[l,a]
        pos[...,0] = axes[0][i]
        active = masks[i%m]
        values = s[active]
        if len(values):
            A = np.empty((len(values),12,12))
            A[:,row,col] = A[:,col,row] = values[:,:78]
            q = (np.linalg.pinv(A,rcond=12*np.finfo(float).eps,hermitian=True)@values[:,78:,None])[...,0]
            q = q.astype('f')
            result[:,:,i][active] = v[:,:,i][active]+np.cross(q[:,:3],pos[active])+q[:,3:6]
        progress(i+1)
    if not np.isfinite(result).all():
        raise ValueError('GGT17 输出含非有限值')
    return result
