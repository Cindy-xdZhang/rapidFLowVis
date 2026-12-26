"""CPU integration on regular grids. One independent RK solve per seed and interval."""
import math
import os
import numpy as np
import numba as nb
from scipy.integrate import RK45

from coreline_integrate import MAX_STEPS, RK4_A, RK4_B, RK4_C, RTOL

# A single table layout keeps RK4, RK5 and adaptive 5(4) in one compiled kernel.
def tableau(a, b, c):
    out = np.zeros((7, 8), dtype=np.float64)
    for j, row in enumerate(a):
        out[j, :len(row)] = row
        out[j, 7] = c[j]
    out[len(b), :len(b)] = b
    out[len(b), 7] = 1
    return out

CLASSIC = tableau(RK4_A, RK4_B, RK4_C)
DOPRI = tableau(RK45.A, RK45.B, RK45.C)
ERROR = np.array(RK45.E, dtype=np.float64)
THREADS = min(nb.config.NUMBA_NUM_THREADS, max(1, int(os.getenv('CORELINE_THREADS', '6'))))


@nb.njit(cache=True, inline='always')
def _coord(u, size):
    u = min(max(u, 0.), size-1.)
    j = min(int(u), size-2)
    return j, u-j


@nb.njit(cache=True)
def _component(g, i, j, k, x, y, z):
    # Keep scipy.ndimage's z,y,x multiplication and summation order. Tiny
    # changes in the sample can change RK45 step rejection near stagnation.
    return (g[k,j,i]*(1-z)*(1-y)*(1-x) + g[k,j,i+1]*(1-z)*(1-y)*x
           +g[k,j+1,i]*(1-z)*y*(1-x) + g[k,j+1,i+1]*(1-z)*y*x
           +g[k+1,j,i]*z*(1-y)*(1-x) + g[k+1,j,i+1]*z*(1-y)*x
           +g[k+1,j+1,i]*z*y*(1-x) + g[k+1,j+1,i+1]*z*y*x)


@nb.njit(cache=True)
def _sample(a, b, bounds, spacing, x, y, z, mix, path):
    nz,ny,nx = a[0].shape
    i, u = _coord((x-bounds[0,0])/spacing[0], nx)
    j, v = _coord((y-bounds[1,0])/spacing[1], ny)
    k, w = _coord((z-bounds[2,0])/spacing[2], nz)
    vx = _component(a[0],i,j,k,u,v,w)
    vy = _component(a[1],i,j,k,u,v,w)
    vz = _component(a[2],i,j,k,u,v,w)
    if path:
        vx += (_component(b[0],i,j,k,u,v,w)-vx)*mix
        vy += (_component(b[1],i,j,k,u,v,w)-vy)*mix
        vz += (_component(b[2],i,j,k,u,v,w)-vz)*mix
    return vx,vy,vz


@nb.njit(cache=True,inline='always')
def _inside(b,x,y,z):
    return (b[0,0]-2e-6 <= x <= b[0,1]+2e-6 and b[1,0]-2e-6 <= y <= b[1,1]+2e-6
            and b[2,0]-2e-6 <= z <= b[2,1]+2e-6)


@nb.njit(cache=True,inline='always')
def _norm(x,y,z):
    return math.sqrt(x*x+y*y+z*z)


@nb.njit(cache=True,nogil=True,parallel=True)
def sample_points(grid,bounds,spacing,points):
    vectors=np.empty((len(points),3),np.float64)
    for n in nb.prange(len(points)):
        x,y,z=points[n]
        a,b,c=_sample(grid,grid,bounds,spacing,x,y,z,0.,False)
        vectors[n,0]=a
        vectors[n,1]=b
        vectors[n,2]=c
    return vectors


@nb.njit(cache=True,nogil=True,parallel=True)
def _interval(a,b,bounds,spacing,path,adaptive,table,stages,atol,step,span,start,sign,
              last,output,sizes,alive,remaining,suggestion,attempts,rejected,flags):
    """Advance one time slab, carrying step control and arc budgets across snapshots."""
    eps = max(1.e-14, span*1.e-12)
    for idx in nb.prange(len(alive)):
        if not alive[idx]:
            continue
        rk = np.empty((7,3),np.float64)
        cursor = MAX_STEPS + sign*sizes[idx]
        x,y,z = output[idx,cursor,0],output[idx,cursor,1],output[idx,cursor,2]
        progress = 0.
        while span-progress>eps and alive[idx]:
            dt = min(suggestion[idx],span-progress)
            h = sign*dt
            attempts[idx] += 1
            qx,qy,qz = x,y,z
            vx,vy,vz = 0.,0.,0.
            for stage in range(stages+1):
                dx,dy,dz = 0.,0.,0.
                for j in range(stage):
                    weight = table[stage,j]
                    dx += weight*rk[j,0]
                    dy += weight*rk[j,1]
                    dz += weight*rk[j,2]
                qx,qy,qz = x+h*dx,y+h*dy,z+h*dz
                if not _inside(bounds,qx,qy,qz):
                    alive[idx]=False
                    break
                f = (progress+dt*table[stage,7])/span
                vx,vy,vz = _sample(a,b,bounds,spacing,qx,qy,qz,f,path)
                length = _norm(vx,vy,vz)
                if not math.isfinite(length) or (not path and stage<stages and length<=1.e-10):
                    alive[idx]=False
                    break
                scale = 1. if path else max(length,1.e-12)
                rk[stage,0]=vx/scale
                rk[stage,1]=vy/scale
                rk[stage,2]=vz/scale
            if not alive[idx]:
                break
            accept = True
            chord = _norm(qx-x,qy-y,qz-z)
            if adaptive:
                ex,ey,ez=0.,0.,0.
                for j in range(7):
                    ex+=ERROR[j]*rk[j,0]
                    ey+=ERROR[j]*rk[j,1]
                    ez+=ERROR[j]*rk[j,2]
                err = _norm(h*ex,h*ey,h*ez)/(atol+RTOL*chord)
                scale = min(5.,max(.2,.9*max(err,1.e-14)**(-.2)))
                suggestion[idx]=min(step, dt*scale)
                if err>1.:
                    accept=False
                    rejected[idx]+=1
                    if suggestion[idx]<=eps:
                        flags[idx]=2
                        alive[idx]=False
                        break
            if accept:
                if path:
                    ratio=min(1.,remaining[idx]/max(chord,1.e-30))
                    if ratio<1.:
                        qx,qy,qz=x+(qx-x)*ratio,y+(qy-y)*ratio,z+(qz-z)*ratio
                        dt*=ratio
                        vx,vy,vz=_sample(a,b,bounds,spacing,qx,qy,qz,(progress+dt)/span,path)
                    remaining[idx]-=chord*ratio
                    if remaining[idx]<=1.e-12:
                        alive[idx]=False
                x,y,z=qx,qy,qz
                progress+=dt
                sizes[idx]+=1
                cursor+=sign
                output[idx,cursor,0]=x
                output[idx,cursor,1]=y
                output[idx,cursor,2]=z
                output[idx,cursor,3]=vx
                output[idx,cursor,4]=vy
                output[idx,cursor,5]=vz
                output[idx,cursor,6]=start+sign*progress if path else start
            if attempts[idx]>=MAX_STEPS and alive[idx]:
                if span-progress>eps or not last:
                    flags[idx]=1
                alive[idx]=False


def setup_threads(n):
    # Numba masks are local to the calling HTTP thread.
    nb.set_num_threads(min(THREADS, max(1, n//32)))


def warmup(mapped=True):
    """Compile the usual float32 contiguous and interleaved layouts on tiny grids."""
    points = np.zeros((1,3), dtype=float)
    bounds = np.array([[-1.,1.]]*3)
    spacing = np.ones(3)
    volume = np.ones((3,3,3,3), dtype=np.float32)
    volume.flags.writeable=False
    for grid in [tuple(volume),tuple(volume[...,i] for i in range(3))]:
        if not mapped and grid[0].flags.c_contiguous:
            grid=tuple(x.copy() for x in grid)
        setup_threads(1)
        sample_points(grid,bounds,spacing,points)
        _interval(grid,grid,bounds,spacing,False,True,DOPRI,6,1e-4,.1,.1,0.,1,True,
                  np.zeros((1,2*MAX_STEPS+1,7)),np.zeros(1,np.int64),np.ones(1,bool),
                  np.ones(1),np.ones(1),np.zeros(1,np.int64),np.zeros(1,np.int64),
                  np.zeros(1,np.int8))


def run(field,i,seeds,path,direction,length,intervals,method,step,initial,arrays=False):
    n=len(seeds)
    setup_threads(n)
    out=np.empty((n,2*MAX_STEPS+1,7),np.float64)
    out[:,MAX_STEPS,:3]=seeds
    out[:,MAX_STEPS,3:6]=initial
    out[:,MAX_STEPS,6]=field.times[i]
    sizes=np.zeros((2,n),np.int64)
    flags=np.zeros(n,np.int8)
    rejected=np.zeros(n,np.int64)
    clipped=False
    table,stages=(CLASSIC,4) if method=='rk4' else (DOPRI,6)
    limit=length/(2 if direction=='both' else 1)
    count=intervals if path else 1
    for side,sign in enumerate((-1,1)):
        if (side==0 and direction=='forward') or (side==1 and direction=='backward'):
            continue
        alive=np.ones(n,bool)
        remaining=np.full(n,limit,dtype=float)
        suggestion=np.full(n,step,dtype=float)
        attempts=np.zeros(n,np.int64)
        for j in range(count):
            if not alive.any():
                break
            a=i+sign*j
            b=a+sign if path else a
            if not 0<=b<len(field.times) or (path and hasattr(field,'interval_available')
                                            and not field.interval_available(a,b)):
                clipped=True
                break
            span=abs(field.times[b]-field.times[a]) if path else limit
            _interval(field.snapshot(a),field.snapshot(b),field.bounds,field.spacing,path,
                      method=='rk45',table,stages,float(min(field.spacing))*1.e-4,
                      float(step),float(span),float(field.times[a]),sign,j==count-1,
                      out,sizes[side],alive,remaining,suggestion,attempts,rejected,flags)
            if (flags==2).any():
                raise ValueError('RK45 未能满足误差要求，请检查种子附近的速度场')
    lines=[out[k,MAX_STEPS-left:MAX_STEPS+right+1] for k,(left,right) in enumerate(sizes.T)]
    return dict(lines=lines if arrays else [line.round(11).tolist() for line in lines],
                clipped=bool(clipped or flags.any()), method=method,step=step,rejected=int(rejected.sum()))
