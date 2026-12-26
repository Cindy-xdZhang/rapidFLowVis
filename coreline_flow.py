"""Physical-space velocity sampling and seeded integration for the local editor.

Array order is [z,y,x]. All returned positions and vectors use [x,y,z].
NetCDF access is serialized because the underlying library need not be thread safe.
"""
from functools import lru_cache
from collections import OrderedDict
from pathlib import Path
import re
import os
from importlib.util import find_spec
from threading import RLock

import numpy as np
from netCDF4 import Dataset
from PIL import Image
from scipy.ndimage import map_coordinates
from scipy.stats import qmc

from coreline_integrate import integrate

IO = RLock()
ACCELERATE = os.getenv('CORELINE_ACCELERATION','1')!='0' and find_spec('numba') is not None
_h5 = None


def open_netcdf(path):
    # Older Windows NetCDF/HDF5 builds pass paths to the system ANSI APIs.
    if os.name=='nt' and not str(path).isascii():
        try:
            str(path).encode('mbcs',errors='strict')
            return Dataset(str(path),encoding='mbcs')
        except (UnicodeError,OSError):
            pass
    return Dataset(str(path))


def prepare_mapping():
    """Load the optional HDF5 reader off the request path. Never wait for it."""
    global _h5
    if not ACCELERATE:
        return
    try:
        import h5py
    except (ImportError, OSError, ValueError):
        return
    _h5 = h5py


class SnapshotCache:
    """Byte-limited LRU shared by all datasets. Live integrations retain their own views."""
    def __init__(self, limit):
        self.limit=limit
        self.entries=OrderedDict()
        self.bytes=0
        self.lock=RLock()

    def get(self, field, i):
        key=(field,i)
        with self.lock:
            if key in self.entries:
                self.entries.move_to_end(key)
                return self.entries[key][0]
            data=field._read_snapshot(i)
            size=sum(a.nbytes for a in data)
            if size<=self.limit:
                while self.bytes+size>self.limit:
                    _,(_,old_size)=self.entries.popitem(last=False)
                    self.bytes-=old_size
                self.entries[key]=(data,size)
                self.bytes+=size
            return data


SNAPSHOTS=SnapshotCache(int(os.getenv('CORELINE_CACHE_MIB','448'))*1024**2)


def contiguous_layout(path, expected):
    """Query HDF5 for byte offsets; never infer a file layout from array size."""
    try:
        with IO, _h5.File(path,'r') as ds:
            layout=[]
            for k in 'uvw':
                d=ds[k]
                offset=d.id.get_offset()
                if (d.shape!=expected or d.chunks or d.external or d.is_virtual or offset is None
                        or d.dtype not in (np.dtype('float32'),np.dtype('float64'))
                        or d.id.get_storage_size()!=d.nbytes or offset+d.nbytes>path.stat().st_size
                        or any(a in d.attrs for a in ('scale_factor','add_offset','_Unsigned'))):
                    return None
                layout.append((offset,d.dtype))
            return layout
    except (ImportError, OSError, ValueError, KeyError, AttributeError):
        return None

DEFAULT_FILES = {
    'cylinder3d': 'halfcylinderRe160.nc',
    'halfcylinderRe320': 'halfcylinderRe320.nc',
    'halfcylinderRe640': 'halfcylinderRe640.nc',
    'deltaWing_resampled': 'deltaWing_mag0_3reesampled.nc',
    'tornado3d': 'tornado3d.nc',
    'SquareCylinder': 'SquareCylinderAmira/SquareCylinder.fileseries',
}


def palettes(root):
    """Sample the center row/column of a color strip. No source images are copied."""
    result = {}
    if root.is_dir():
        for path in sorted(root.iterdir()):
            if path.suffix.lower() not in ('.png', '.jpg', '.jpeg', '.bmp'):
                continue
            try:
                with Image.open(path) as image:
                    values = np.asarray(image.convert('RGB'))
                h, w, _ = values.shape
                strip = values[h//2] if w >= h else values[:, w//2]
                colors = strip[np.linspace(0, len(strip)-1, 128).round().astype(int)]
                result[path.stem.removeprefix('colormap_')] = ['#%02x%02x%02x' % tuple(c) for c in colors]
            except (OSError, ValueError):
                continue
    return result


def amira(path):
    with path.open('rb') as f:
        header, marker, _ = f.read(4096).partition(b'\n@1\n')
    if not marker or b'BINARY-LITTLE-ENDIAN' not in header or b'float[3]' not in header:
        raise ValueError('只支持小端 float[3] Amira 网格')
    def numbers(label, n):
        return header.split(label, 1)[1].replace(b',', b' ').split()[:n]
    shape = tuple(map(int, numbers(b'define Lattice', 3)))
    bounds = np.array(numbers(b'BoundingBox', 6), float).reshape(3, 2)
    return shape, bounds, len(header)+len(marker)


class Field:
    def __init__(self, path):
        self.accelerated = ACCELERATE
        self.path = path
        self.layout = None
        self._layout_shape = None
        self.series = None
        self.axes = None
        if path.suffix == '.fileseries':
            text = path.read_text()
            first, last = map(float, re.search(r'AdditionalBounds\s+(\S+)\s+(\S+)', text).groups())
            self.series = [path.parent / line.strip() for line in text.splitlines() if line.strip().endswith('.am')]
            self.times = np.linspace(first, last, len(self.series))
            self.shape, self.bounds, _ = amira(self.series[0])
        else:
            with IO, open_netcdf(path) as ds:
                def axis(k):
                    return np.asarray(ds[k if k in ds.variables else k+'dim'][:], float)
                axes = [axis(k) for k in 'xyz']
                self.axes = tuple(axes)
                self.shape = tuple(map(len, axes))
                self.bounds = np.array([[a[0], a[-1]] for a in axes])
                for a in axes:
                    if not np.allclose(a, np.linspace(a[0], a[-1], len(a)), atol=3e-6):
                        raise ValueError('需要等距速度网格')
                self.accelerated &= all(ds[k].dtype in (np.dtype('float32'),np.dtype('float64')) for k in 'uvw')
                self.times = axis('t') if ds['u'].ndim == 4 else np.array([0.])
                expected = ((len(self.times),) if ds['u'].ndim == 4 else ()) + self.shape[::-1]
                if any(ds[k].shape != expected for k in 'uvw'):
                    raise ValueError('速度分量与 (t,z,y,x) 网格不一致')
                if self.accelerated and ds.data_model.startswith('NETCDF4'):
                    self._layout_shape = expected
        if not np.all(np.diff(self.times) > 0):
            raise ValueError('速度时间轴必须严格递增')
        self.spacing = np.ptp(self.bounds, axis=1)/(np.array(self.shape)-1)
        if not np.all(self.spacing > 0):
            raise ValueError('无效的网格间距')

    def match(self, frame):
        if not np.allclose(self.bounds, frame['bounds_xyz'], atol=3e-6):
            raise ValueError('速度场与标注物理范围不一致')
        if frame['steady'] and len(self.times) == 1:
            return 0
        t = float(frame['time'])
        i = int(np.argmin(abs(self.times-t)))
        if not np.isclose(self.times[i], t, atol=1e-6, rtol=1e-6):
            raise ValueError('标注时刻未匹配到原始速度快照')
        return i

    def snapshot(self, i):
        return SNAPSHOTS.get(self,i)

    def _read_snapshot(self, i):
        if not 0<=i<len(self.times):
            raise ValueError('快照编号超出时间范围')
        # When startup is still in progress, use the ordinary NetCDF slice.
        # Try direct mapping on the next cache miss once the reader is ready.
        if self._layout_shape and _h5 is not None:
            self.layout=contiguous_layout(self.path,self._layout_shape)
            self._layout_shape=None
        if self.layout:
            size=int(np.prod(self.shape))
            return tuple(np.memmap(self.path,mode='r',dtype=dtype,
                                   offset=start+i*size*dtype.itemsize,shape=self.shape[::-1])
                         for start,dtype in self.layout)
        if self.series:
            shape, bounds, offset = amira(self.series[i])
            if shape != self.shape or not np.allclose(bounds, self.bounds):
                raise ValueError('Amira 网格不一致')
            grid = np.memmap(self.series[i], mode='r', offset=offset, dtype='<f4', shape=shape[::-1]+(3,))
            return tuple(grid[..., j] for j in range(3))
        with IO, open_netcdf(self.path) as ds:
            ds.set_auto_mask(False)
            return tuple(np.asarray(ds[k][i] if ds[k].ndim == 4 else ds[k][:]) for k in 'uvw')

    def sample(self, i, points):
        if getattr(self,'accelerated',False):
            from coreline_kernels import sample_points, setup_threads
            setup_threads(len(points))
            return sample_points(self.snapshot(i),self.bounds,self.spacing,np.ascontiguousarray(points,dtype=np.float64))
        coords = ((points-self.bounds[:, 0])/self.spacing).T[::-1]
        return np.column_stack([map_coordinates(a, coords, order=1, mode='nearest', output=float)
                                for a in self.snapshot(i)])

    def sample_sparse(self, i, points):
        """One-off display queries can avoid materializing a derived grid."""
        return self.sample(i, points)

    def inside(self, points):
        return ((points >= self.bounds[:, 0]-2e-6) & (points <= self.bounds[:, 1]+2e-6)).all(axis=1)


def region_reader(field, i):
    """Return xyz dimensions and an xyz half-open box -> z,y,x,3 reader.

    Keep the snapshot alive over a complete trace. Derived fields may instead
    solve just the requested box, using the same global coordinate system.
    """
    if hasattr(field,'region_reader'):
        local = field.region_reader(i)
        if local is not None:
            return np.asarray(field.shape),local
    components = field.snapshot(i)
    def read(start,stop):
        region = tuple(slice(a,b) for a,b in zip(start[::-1],stop[::-1]))
        return np.stack([a[region] for a in components],axis=-1)
    return np.asarray(components[0].shape[::-1]),read


def validate_points(data, limit):
    points = np.asarray(data, dtype=float)
    if (points.ndim != 2 or points.shape[1] != 3 or not 1 <= len(points) <= limit
            or not np.isfinite(points).all()):
        raise ValueError('无效的三维位置或数量超过限制')
    return points


def sample_path_vertices(field, points, times):
    """Sample another field at each path vertex's physical time, once per snapshot."""
    t = np.asarray(times, dtype=float)
    axis = field.times
    if t.shape != (len(points),) or not np.isfinite(t).all():
        raise ValueError('每个迹线采样点需要一个有效时刻')
    if np.any((t < axis[0]-1e-9) | (t > axis[-1]+1e-9)):
        raise ValueError('迹线采样时刻超出速度场时间范围')
    t = np.clip(t, axis[0], axis[-1])
    hi = np.searchsorted(axis, t)
    lo = np.where(axis[hi] == t, hi, hi-1)
    weight = np.divide(t-axis[lo], axis[hi]-axis[lo], out=np.zeros_like(t), where=hi!=lo)
    frames = np.union1d(lo, hi)
    if len(frames) > 33:  # Up to 16 integration intervals in each direction.
        raise ValueError('迹线采样跨越的快照过多')
    result = np.zeros_like(points, dtype=float)
    for index in frames:
        w = np.where(lo == index, 1-weight, 0.) + np.where(hi == index, weight, 0.)
        ids = np.flatnonzero(w)
        result[ids] += field.sample_sparse(int(index), points[ids])*w[ids, None]
    return result


DOMAIN_COUNTS = (400, 800, 1800, 4000, 8000)


def domain_seeds(bounds, count, batch, offset):
    """Reproducible physical-domain samples independent of labels and IVD."""
    if (type(count) is not int or count not in DOMAIN_COUNTS or type(batch) is not int
            or not 0 <= batch <= 100000 or type(offset) is not int or not 0 <= offset < count):
        raise ValueError('无效的全域播种数量或批次')
    sampler = qmc.Halton(3, scramble=True, seed=batch)
    if offset:
        sampler.fast_forward(offset)
    cloud = sampler.random(min(400, count-offset))
    return bounds[:,0]+cloud*np.ptp(bounds,axis=1)


def display_line(line, seed, limit):
    """Limit display vertices only, preserving both ends and the seed."""
    if len(line) <= limit:
        return line
    ids = np.linspace(0, len(line)-1, limit-1).round().astype(int)
    middle = np.argmin(((np.asarray(line)[:, :3]-seed)**2).sum(axis=1))
    ids=np.unique(np.append(ids, middle))
    return line[ids] if isinstance(line,np.ndarray) else [line[k] for k in ids]


class FlowTools:
    def __init__(self, paths, record, observed=None):
        self.observed = observed
        self.observers = {}
        self.paths = paths
        self.record = record
        # NetCDF I/O is serialized independently. Long PV/domain jobs should not
        # force interactive seeding and style sampling to wait behind them.
        self.locks = {name:RLock() for name in ('integrate','domain','sample','pv')}

    @lru_cache(maxsize=8)
    def load(self, flow):
        path = self.paths.get(flow)
        if not path or not path.is_file():
            raise ValueError('找不到原始速度场，请检查 raw_root 或 raw_files')
        return Field(path)

    def velocity(self, key, source='raw', *, observer_radius=None, observer=None):
        """Resolve one time index on the original velocity grid for any tool."""
        frame = self.record(key)
        field = self.load(frame['flow'])
        i = field.match(frame)
        if source in ('relative', 'observer'):
            if frame.get('dimension')==2 or frame['steady'] or not self.observed:
                raise ValueError('本帧无相对速度场')
            provider, options = self.observed, observer_radius
            if observer is not None:
                if not isinstance(observer,dict) or not isinstance(observer.get('id'),str):
                    raise ValueError('无效的参考系选择')
                package = self.observers.get(observer['id'])
                if not package:
                    raise ValueError('未注册的参考系求解器')
                provider, options = package.load(), observer.get('options')
            field = provider.field(frame['flow'], field, options, source)
        elif source != 'raw':
            raise ValueError('未知的速度场')
        return field, i

    def run(self, op, body, *, arrays=False):
        with self.locks[op]:
            field, i = self.velocity(body['key'], body.get('source','raw'),
                                     observer_radius=body.get('observerRadius'), observer=body.get('observer'))
            if op == 'pv':
                from coreline_pv import trace
                return trace(field,i,validate_points(body['points'],1)[0],
                             float(body['radius']),float(body['extent']),float(body['step']))
            if op == 'sample':
                points = validate_points(body['points'], 200000)
                if not field.inside(points).all():
                    raise ValueError('采样点超出原始速度场范围')
                v=(sample_path_vertices(field, points, body['times']) if 'times' in body
                   else field.sample_sparse(i, points))
                return dict(vectors=v if arrays else v.round(8).tolist())
            domain = op == 'domain'
            if domain and body.get('seeding') == 'explicit':
                # Explicit glyph positions use the same batched integration and
                # display budget as the full-domain sampler, without reseeding.
                seeds = validate_points(body['points'], 400)
                count, offset = body['count'], body['offset']
                if (type(count) is not int or type(offset) is not int or
                        not 0 <= offset < offset+len(seeds) <= count <= max(DOMAIN_COUNTS)):
                    raise ValueError('无效的采样点批次')
            elif domain:
                seeds = domain_seeds(field.bounds, body['count'], body['batch'], body['offset'])
            else:
                seeds = validate_points(body['points'], 64)
            result = integrate(field, i, seeds,
                             body['mode'], body['direction'], float(body['length']), int(body['intervals']),
                             method=body.get('method', 'rk45'),
                             step=float(body['step']) if body.get('step') is not None else None, arrays=True)
            if domain:
                limit = 192000 // body['count']
                result['sampled'] = any(len(line)>limit for line in result['lines'])
                result['lines'] = [display_line(line, p, limit)
                                   for line, p in zip(result['lines'], seeds)]
            if not arrays:
                result['lines']=[line.round(11).tolist() for line in result['lines']]
            return result
