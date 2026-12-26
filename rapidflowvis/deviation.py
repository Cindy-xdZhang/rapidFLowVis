"""Compute an IVD preview from one raw frame, with bounded scratch storage."""
import numpy as np


def weights(x):
    d=np.diff(x)
    return np.r_[d[0]/2,(d[:-1]+d[1:])/2,d[-1]/2]


def deviation(field,index):
    axes=getattr(field,'axes',None)
    if axes is None:
        axes=[np.linspace(*b,n) for b,n in zip(field.bounds,field.shape)]
    if min(field.shape)<3:
        raise ValueError('IVD 需要沿每个方向至少三个网格点')
    source=field.snapshot(index)
    nx,ny,nz=field.shape
    depth=max(3,750000//(nx*ny))
    x,y,z=axes
    area=weights(y)[:,None]*weights(x)
    wz=weights(z)
    # Accumulate in z,y,x order. Each component uses the same whole-domain
    # trapezoidal mean, including both boundaries, as the FMT reference.
    def curl(a,b):
        out=np.empty((nz,ny,nx),dtype=np.float64)
        total=0.
        for lo in range(0,nz,depth):
            hi=min(lo+depth,nz)
            start,stop=max(lo-2,0),min(hi+2,nz)
            def derivative(k,j):
                data=np.asarray(source[k][start:stop],dtype=np.float64)
                axis=axes[j][start:stop] if j==2 else axes[j]
                return np.gradient(data,axis,axis=2-j,edge_order=2)[lo-start:hi-start]
            slab=out[lo:hi]
            np.subtract(derivative(b,a),derivative(a,b),out=slab)
            if not np.isfinite(slab).all():
                raise ValueError('速度快照含无效值，无法计算 IVD')
            values=(slab*(wz[lo:hi,None,None]*area)).ravel()
            values[0]+=total
            np.cumsum(values,out=values)
            total=values[-1]
        out-=total/(wz.sum()*area.sum())
        np.square(out,out=out)
        return out
    magnitude=curl(1,2)
    magnitude+=curl(2,0)
    magnitude+=curl(0,1)
    np.sqrt(magnitude,out=magnitude)
    return magnitude.astype('f4')
