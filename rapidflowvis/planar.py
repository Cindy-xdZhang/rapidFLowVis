"""Native 2-D NetCDF snapshots and physical-space slicing for LIC."""
import numpy as np
from coreline_flow import Field, IO, open_netcdf


class Planar(Field):
    dimension = 2
    accelerated = False  # The volume kernels always address two adjacent z planes.

    def setup(self, x, y, times):
        self.times = np.asarray(times, dtype=float)
        self.shape = (len(x), len(y), 1)
        self.axes = (x, y)
        if (not len(self.times) or self.times.ndim != 1 or not np.isfinite(self.times).all()
                or not (np.diff(self.times) > 0).all()):
            raise ValueError('二维场需要严格递增的时间轴')
        for a in self.axes:
            if (a.ndim != 1 or len(a) < 2 or not np.isfinite(a).all() or a[-1] <= a[0]
                    or not np.allclose(a, np.linspace(a[0], a[-1], len(a)), atol=3e-6)):
                raise ValueError('二维场需要规则的 x、y 坐标')
        self.bounds = np.array([[x[0], x[-1]], [y[0], y[-1]], [0., 0.]], dtype=float)
        d = [(a[-1]-a[0])/(len(a)-1) for a in self.axes]
        self.spacing = np.array([*d, min(d)])

    def __init__(self, path):
        self.path = path
        with IO, open_netcdf(path) as ds:
            def coordinate(*names):
                key = next((k for k in names if k in ds.variables), None)
                if not key or ds[key].ndim != 1:
                    raise ValueError('缺少一维坐标 '+names[0])
                return ds[key].dimensions[0], np.asarray(ds[key][:], dtype=float)
            dx, x = coordinate('x','xdim','X')
            dy, y = coordinate('y','ydim','Y')
            dt, t = coordinate('t','time','tdim','Time')
            self.keys = next((keys for keys in [('u','v'),('U','V'),('vx','vy')] if all(k in ds.variables for k in keys)), None)
            if not self.keys:
                raise ValueError('二维场需要两个速度分量 u 和 v')
            dims = ds[self.keys[0]].dimensions
            if len(dims)!=3 or set(dims)!={dx,dy,dt} or ds[self.keys[1]].dimensions!=dims:
                raise ValueError('二维场的速度分量必须共享时间、x 和 y 三个维度')
            self.time_axis = dims.index(dt)
            self.transpose = dims.index(dx)<dims.index(dy)
            self.sx, self.sy = (1 if a[0]<a[-1] else -1 for a in (x,y))
            self.setup(x[::self.sx], y[::self.sy], t)

    def _read_snapshot(self, i):
        index = [slice(None)]*3
        index[self.time_axis] = i
        with IO, open_netcdf(self.path) as ds:
            def component(key):
                a = np.ma.filled(ds[key][tuple(index)].astype(float),np.nan)
                a = a.T if self.transpose else a
                return np.ascontiguousarray(a[None,::self.sy,::self.sx])
            u,v = map(component,self.keys)
            return u,v,np.zeros_like(u)


class DoubleGyre(Planar):
    def __init__(self):
        self.setup(np.linspace(0,2,257), np.linspace(0,1,129), np.arange(60)/6)

    def _read_snapshot(self, i):
        x,y = np.meshgrid(*self.axes)
        a = .25*np.sin(.2*np.pi*self.times[i])
        f = a*x*x+(1-2*a)*x
        u = -.1*np.pi*np.sin(np.pi*f)*np.cos(np.pi*y)
        v = .1*np.pi*np.cos(np.pi*f)*np.sin(np.pi*y)*(2*a*x+1-2*a)
        return u[None],v[None],np.zeros_like(u[None])


def slice_vectors(field, i, body):
    """Sample an orthonormal plane and project before normalizing direction."""
    frame = np.asarray([body[k] for k in ('origin','u','v')], dtype=float)
    if frame.shape != (3,3) or not np.isfinite(frame).all():
        raise ValueError('切片坐标无效')
    origin = frame[0]
    basis = frame[1:]
    if not np.allclose(basis@basis.T, np.eye(2), atol=1.e-6):
        raise ValueError('切片需要正交单位基')
    size = np.asarray(body['size'],dtype=float)
    if size.shape!=(2,) or not np.isfinite(size).all() or np.any(size<=0) or np.any(size>2*np.linalg.norm(np.ptp(field.bounds,axis=1))):
        raise ValueError('切片尺寸无效')
    resolution = body['resolution']
    if type(resolution) is not int or not 16<=resolution<=768:
        raise ValueError('切片采样分辨率应在 16–768 之间')
    w,h = map(int,np.maximum(2,np.round(resolution*size/size.max())))
    xyz = (origin + np.linspace(0,size[0],w)[None,:,None]*basis[0]
           + np.linspace(0,size[1],h)[:,None,None]*basis[1]).reshape(-1,3)
    mask = field.inside(xyz)
    pixels = np.zeros((len(xyz),4),dtype='<f4')
    if mask.any():
        velocities = field.sample_sparse(i, np.clip(xyz[mask],*field.bounds.T))
        projected = velocities@basis.T
        valid = np.isfinite(projected).all(axis=1)
        indices = np.flatnonzero(mask)[valid]
        pixels[indices,:2] = projected[valid]
        pixels[indices,2] = np.linalg.norm(projected[valid],axis=1)
        pixels[indices,3] = 1.
    peak = float(pixels[:,2].max())
    if not np.isfinite(peak):
        raise ValueError('场中有无效向量')
    if peak>0:
        pixels[:,:3] /= peak
    return dict(layout='plane',width=w,height=h,peak=peak), pixels
