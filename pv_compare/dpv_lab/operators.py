"""Three differentiable PV operators for a regular Catmull-Rom velocity grid.
Discovery is discrete. Only apply derivatives to locally stable, regular roots.
The forward kernels do not import any reference solver or stored targets.
"""
import ctypes as ct
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import os
import numpy as np
import torch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
METHODS = ('lift', 'triangle', 'interval')
LEVEL = dict(lift=2,triangle=4,interval=3,raw_triangle=4,guarded=4)


@lru_cache(None)
def library():
    name = 'search_pair.dll' if os.name=='nt' else 'libsearch_pair.so'
    lib = ct.CDLL(str(ROOT/'tmp'/'dpv_lab'/name))
    f = np.ctypeslib.ndpointer(dtype=np.float64,flags='C_CONTIGUOUS')
    i = np.ctypeslib.ndpointer(dtype=np.int32,flags='C_CONTIGUOUS')
    lib.query.argtypes=[f,i,f,f,f]+[ct.c_int]*4+[ct.c_double,f,f,ct.c_void_p]
    lib.enumerate_roots.argtypes=[f,i,f,i]+[ct.c_int]*3+[f,ct.c_int,ct.c_void_p]
    return lib


def validate(v,h,method,level):
    modes = METHODS+('raw_triangle','guarded')
    if method not in modes:
        raise ValueError('unknown method')
    level = LEVEL[method] if level is None else level
    if not isinstance(level,int) or not 1<=level<=(5 if method in ('interval','guarded') else 8):
        raise ValueError('invalid search level')
    if (v.device.type!='cpu' or v.dtype!=torch.double or v.ndim!=4 or
            v.shape[-1]!=3 or min(v.shape[:3])<2):
        raise ValueError('grid must be CPU float64 [nx,ny,nz,3]')
    if h.shape!=(3,) or h.requires_grad or (h<=0).any() or not torch.isfinite(h).all():
        raise ValueError('spacing must be fixed, positive and finite')
    raw=v.detach().contiguous().numpy()
    if not np.isfinite(raw).all():
        raise ValueError('non-finite grid')
    return raw, np.array(raw.shape[:3],np.int32), h.contiguous().numpy(), modes.index(method),level


def weights(t):
    return (torch.stack((-.5*t*(1-t)**2, 1-2.5*t*t+1.5*t**3, .5*t+2*t*t-1.5*t**3,
                         -.5*t*t*(1-t)),2),
            torch.stack((-.5+2*t-1.5*t*t, -5*t+4.5*t*t, .5+4*t-4.5*t*t, -t+1.5*t*t),2),
            torch.stack((2-3*t, -5+9*t, 4-9*t, 3*t-1),2))


def jet(grid,h,p):
    """v, J and Da from one gather of the 64 supporting nodes per root."""
    high = torch.tensor(grid.shape[:3])-1
    c = torch.minimum((p/h).floor().long().clamp_min(0),high-1)
    w,d,e = weights(p/h-c)
    d,e = d/h[:,None],e/h[:,None].square()
    index = torch.minimum((c[:,:,None]+torch.arange(-1,3)).clamp_min(0), high[:,None])
    x,y,z = index.unbind(1)
    g = grid[x[:,:,None,None],y[:,None,:,None],z[:,None,None,:]].flatten(1,3)
    combo = ((w,w,w),(d,w,w),(w,d,w),(w,w,d),
             (e,w,w),(d,d,w),(d,w,d),(w,e,w),(w,d,d),(w,w,e))
    def basis(u,v,s):
        return (u[:,0,:,None,None]*v[:,1,None,:,None]*s[:,2,None,None,:]).flatten(1)
    coef=torch.stack([basis(*a) for a in combo],1)
    vj=coef[:,:4]@g
    v,J=vj[:,0],vj[:,1:].mT
    with torch.no_grad():
        H=(coef[:,4:]@g)[:,[0,1,2,1,3,4,2,4,5]].reshape(-1,3,3,3)
        Da=J@J+(H*v[:,None,:,None]).sum(2).mT
    return v,J,Da


def secondary(grid,other):
    if other is None:
        return None
    if (other.shape!=grid.shape or other.device!=grid.device or other.dtype!=grid.dtype
            or not torch.isfinite(other).all()):
        raise ValueError('second vector field must be finite and match the grid')
    return other.contiguous()


def implicit(grid,h,p,q,n,rtol=1e-9,other=None):
    """First-order lift. Jacobian row and column scaling preserve the IFT."""
    v,J,Da=jet(grid,h,p)
    if other is None:
        a=(J@v.unsqueeze(-1)).squeeze(-1)
    else:
        a,Da,_=jet(other,h,p)
        flip=a.detach().square().sum(1)>v.detach().square().sum(1)
        m=flip[:,None]
        v,a=torch.where(m,a,v),torch.where(m,v,a)
        m=m.unsqueeze(-1)
        J,Da=torch.where(m,Da,J),torch.where(m,J,Da)
    with torch.no_grad():
        mag=v.norm(dim=1)
        lam=(v*a).sum(1)/mag.square().clamp_min(1e-30)
        B=Da-lam[:,None,None]*J
        scale=B.norm(dim=(1,2)).clamp_min(1e-30)
        H=p.new_zeros(len(p),4,4)
        H[:,:3,:3]=B/scale[:,None,None]
        H[:,:3,3]=-v/mag[:,None].clamp_min(1e-30)
        H[:,3,:3]=n
        sv=torch.linalg.svdvals(H)
        ratio=sv[:,-1]/sv[:,0]
        ok=(ratio>rtol)&(mag>1e-15)
        H[~ok]=torch.eye(4,dtype=p.dtype)
    if torch.is_grad_enabled() and (v.requires_grad or a.requires_grad or q.requires_grad or n.requires_grad):
        rhs=torch.cat(((a-lam[:,None]*v)/scale[:,None],((p-q)*n).sum(1,keepdim=True)),1)
        p=p-torch.linalg.solve(H,(rhs-rhs.detach()).unsqueeze(-1))[:,:3,0]
    return p,ok,ratio


@dataclass
class Result:
    points: torch.Tensor
    valid: torch.Tensor
    conditioning: torch.Tensor
    details: dict
    endpoints: torch.Tensor

    def complete(self):
        if not self.valid.all():
            raise ValueError('incomplete intersections')
        return self.points


def intersections(grid,spacing,centers,normals,method='guarded',*,level=None,depth=3,
                  radius=4.,rtol=1e-9,exhaustive=False,other=None):
    """Closest discovered swirling PV intersection in each query ball.
    lift returns continuous roots. triangle and interval return chord hits.
    By default use (v, Jv) and require swirl. Pass other=W for general
    (v, W) without swirl. Both grids and planes support first derivatives.
    """
    h=torch.as_tensor(spacing,dtype=torch.double,device='cpu')
    v,shape,step,mode,count=validate(grid,h,method,level)
    other=secondary(grid,other)
    q,n=centers,normals
    if (q.ndim!=2 or q.shape[1]!=3 or q.shape!=n.shape or q.device.type!='cpu'
            or n.device.type!='cpu' or q.dtype!=torch.double or n.dtype!=torch.double
            or not torch.isfinite(q).all() or not torch.isfinite(n).all()
            or (n.norm(dim=1)==0).any() or not 0<rtol<1 or not np.isfinite(radius)
            or not 0<radius or not isinstance(depth,int) or not 0<=depth<=5):
        raise ValueError('invalid query or solver settings')
    n=torch.nn.functional.normalize(n,dim=1)
    raw=np.full((len(q),11),np.nan)
    stats=np.zeros(3)
    err=library().query(v,shape,step,q.detach().contiguous().numpy(),
                        n.detach().contiguous().numpy(),len(q),mode+10*int(exhaustive),count,depth,radius,raw,stats,
                        None if other is None else other.data_ptr())
    if err:
        raise RuntimeError('native solver failed')
    buf=torch.from_numpy(raw)
    found=torch.isfinite(buf[:,0])
    idx,=torch.where(found)
    pts=torch.full_like(q,float('nan'))
    cond=torch.zeros(len(q),dtype=q.dtype)
    valid=found.clone()
    endpoints=buf[:,3:].reshape(len(q),2,4)
    if len(idx):
        if mode==0:
            x,ok,condition=implicit(grid,h,buf[idx,:3],q[idx],n[idx],rtol,other)
        else:
            r=endpoints[idx].reshape(-1,4)
            xyz=r[:,:3]
            axes=torch.eye(3,dtype=q.dtype)[r[:,3].long()]
            y,accept,ratio=implicit(grid,h,xyz,xyz,axes,rtol,other)
            a,b=y.reshape(-1,2,3).unbind(1)
            normal=n[idx]
            l=((q[idx]-a)*normal).sum(1)
            denom=((b-a)*normal).sum(1)
            condition=ratio.reshape(-1,2).min(1).values
            frac=l/denom
            x=a+frac[:,None]*(b-a)
            ok=accept.reshape(-1,2).all(1)&(denom.abs()>rtol*(a-b).norm(dim=1))
        pts[idx[ok]]=x[ok]
        valid[idx]=ok
        cond[idx]=condition
    return Result(pts,valid,cond,dict(searches=int(stats[0]),cells=int(stats[1]),
                  unresolved=int(stats[2]),rejected=int((found&~valid).sum())),endpoints)


def face_roots(grid,spacing,addresses,method='guarded',*,level=None,rtol=1e-9,other=None):
    """Given (i,j,k,axis) lower-face addresses, return indices and regular roots.
    No swirl filtering. Locations live on fixed physical faces.
    """
    h=torch.as_tensor(spacing,dtype=torch.double,device='cpu')
    v,shape,step,mode,count=validate(grid,h,method,level)
    other=secondary(grid,other)
    if not 0<rtol<1:
        raise ValueError('invalid conditioning threshold')
    a=np.asarray(addresses)
    if (a.ndim!=2 or a.shape[1]!=4 or a.dtype.kind not in 'iu' or (a<0).any()
            or (a[:,3]>2).any() or (a[:,:3]>=shape-1).any()):
        raise ValueError('bad face addresses')
    a=np.ascontiguousarray(a,np.int32)
    cap=max(32,len(a)*2)
    while True:
        raw=np.empty((cap,4))
        size=library().enumerate_roots(v,shape,step,a,len(a),mode,count,raw,cap,
                                      None if other is None else other.data_ptr())
        if size!=-1:break
        cap*=2
    if size<0:
        raise RuntimeError('face solver failed')
    if size==0:return torch.empty(0,dtype=torch.long),grid.new_empty(0,3)
    r=torch.from_numpy(raw[:size])
    rows=r[:,0].long()
    p=r[:,1:]
    n=torch.eye(3,dtype=p.dtype)[torch.tensor(a[:,3],dtype=torch.long)[rows]]
    pts,ok,_=implicit(grid,h,p,p,n,rtol,other)
    return rows[ok],pts[ok]
