"""Time stencils and rigid-body operators shared by observer plugins."""
import hashlib

import numpy as np


def stencil(times, i):
    """Use the original velocity time axis, never the sparse annotation order."""
    n = len(times)
    if not 0 <= i < n or n < 2:
        raise ValueError('参考系求解需要至少两帧非定常速度数据')
    if i == 0 or i == n-1:
        return (i, 1 if i == 0 else i-1), 'forward' if i == 0 else 'backward'
    step = (times[-1]-times[0])/(n-1)
    uniform = np.allclose(np.diff(times), step, rtol=2e-4, atol=abs(step)*1.e-6)
    return (i-1,i,i+1), 'centered' if uniform else 'nonuniform'


def inputs(raw, i):
    ids, scheme = stencil(raw.times, i)
    series = np.empty((3,*raw.shape[::-1],3), dtype=np.float32)
    t0 = dt = 0.
    if scheme == 'centered':
        dt = float((raw.times[-1]-raw.times[0])/(len(raw.times)-1))
        t0 = float(raw.times[0])+(i-1)*dt
        for j,index in enumerate(ids):
            for k,value in enumerate(raw.snapshot(index)):
                series[j,...,k] = value
    else:
        # The native nonuniform branch accepts an explicit physical derivative.
        # First/last snapshots use one-sided first differences just as the
        # full-series reference does. No extrapolated time planes are sampled.
        center = raw.snapshot(i)
        for k,value in enumerate(center):
            series[1,...,k] = value
        series[2].fill(0)
        if scheme == 'nonuniform':
            a,b = np.diff(raw.times[list(ids)])
            left,right = raw.snapshot(i-1),raw.snapshot(i+1)
            for k,v in enumerate(center):
                series[0,...,k] = (b/(a+b))*((v-left[k])/a) + (a/(a+b))*((right[k]-v)/b)
        else:
            for k,other in enumerate(raw.snapshot(ids[1])):
                series[0,...,k] = (other-center[k])/(raw.times[ids[1]]-raw.times[i])
    if not all(np.isfinite(s).all() for s in series):
        raise ValueError('输入速度或时间差分含非有限值')
    return series,t0,dt


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def skew(x):
    a = np.zeros((*x.shape,3),dtype=x.dtype)
    for k in range(3):
        a[...,(k+2)%3,(k+1)%3]=x[...,k]
        a[...,(k+1)%3,(k+2)%3]=-x[...,k]
    return a
