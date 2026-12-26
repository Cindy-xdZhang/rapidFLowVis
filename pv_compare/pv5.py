"""V5. Scale-normalized PV, reversible edge checks and fixed-section differentiation.

Every row must be an independent spatial query. Connectedness decisions are
detached and conditional. All lengths in the experiments use units of h.
"""
from dataclasses import dataclass
import math
from copy import deepcopy
import torch
if __package__:
    from .general_pv import pv_intersections, velocity_pair
    from .curve_loss import curve_loss, _measure
else:
    from general_pv import pv_intersections, velocity_pair
    from curve_loss import curve_loss, _measure

def position_loss(predicted,target,sigma=3.,block=128):
    """Position-only kernel with a linear-size first-order attachment.

    Includes the gradient of normalized edge masses. The largest temporary
    has block*N*3 entries. Does not provide higher derivatives.
    """
    if sigma<=0 or block<1:raise ValueError("invalid kernel settings")
    x,a,_=_measure(predicted,sigma,False)
    y,b,_=_measure(target,sigma,False)
    p=torch.cat([x,y]);m=torch.cat([a,-b])
    with torch.no_grad():
        dm=torch.empty_like(m)
        dp=torch.empty_like(p)
        for i in range(0,len(m),block):
            sl=slice(i,i+block)
            r=p[None]-p[sl,None]
            w=torch.exp(r.square().sum(-1)*(-.5/sigma**2))*m[None]
            dm[sl]=2*sigma**2*w.sum(1)
            dp[sl]=2*m[sl,None]*(w[...,None]*r).sum(1)
        value=(m@dm)*.5
    return value+((p-p.detach())*dp).sum()+((m-m.detach())*dm).sum()

def balanced_pair(pair, scales):
    """Two positive per-field reference scales. Never divide by pointwise speed."""
    def normalized(x):
        a,b,*mask=pair(x)
        s=torch.as_tensor(scales,dtype=x.dtype,device=x.device).detach()
        if s.shape!=(2,) or not (torch.isfinite(s)&(s>0)).all():
            raise ValueError("Need two positive, finite field reference scales")
        return (a/s[0],b/s[1],*mask)
    return normalized

def core_pair(field, speed, chart='axis'):
    """Implicit extended core [q_r, v/U], or [v/U, Jv/U^2] on h coordinates."""
    speed=torch.as_tensor(speed).detach()
    if not (speed.numel()==1 and torch.isfinite(speed) and speed>0):
        raise ValueError('A nonzero velocity reference is required')
    if hasattr(field,'sample'):
        class Scaled:
            def sample(self,x):
                v,J=field.sample(x)
                return v/speed,J/speed
        scaled=Scaled()
    else:
        def scaled(x):return field(x)/speed
    if chart not in ('axis','convective'):raise ValueError(chart)
    return velocity_pair(scaled,criterion=chart,swirl=True)

def intersections(pair,centers,normals,*,initial=None,upper=None,motion='section',radius=4.,tol=None):
    if tol is None:tol=1e-9 if centers.dtype==torch.double else 1e-5
    return pv_intersections(pair,centers,normals,initial=initial,
        bounds=None if upper is None else (0,upper),max_distance=radius,
        tolerance=tol,relative_tolerance=tol,motion=motion)

def refine(c,n,m):
    """Linearly subdivide target chords and interpolate normals. No new labels."""
    if m<1:raise ValueError(m)
    s=torch.arange((len(c)-1)*m+1,device=c.device,dtype=c.dtype)/m
    i=s.long().clamp_max(len(c)-2)
    t=(s-i)[:,None]
    a=c[i]+(c[i+1]-c[i])*t
    d=n[i]+(n[i+1]-n[i])*t
    return a,torch.nn.functional.normalize(d,dim=1)

def split_faces(pair,vertices,spacing,upper,*,radius=.25,eps=1e-8):
    """Optional face-conforming Section polygon for a zero-origin regular grid.

    Use only on a preselected simple run. Freeze the list of transverse chord
    crossings, then solve each constrained PV root in its physical face. Reject
    ambiguous edge/corner events or inconsistent cell walks, never fill gaps.
    This cannot see hidden excursions through a face and back.
    """
    x=vertices.detach()
    if not torch.isfinite(x).all():raise ValueError('incomplete interval')
    scale=torch.as_tensor(spacing,device=x.device,dtype=x.dtype).expand(3)
    g=x/scale
    if ((g-g.round()).abs()<eps).any():
        raise ValueError('Existing sample on a grid face: move its section first')
    start=g[:-1]
    delta=g.diff(dim=0)
    events=[]
    for i,j in torch.nonzero(start.floor()!=g[1:].floor()).tolist():
        a,b=sorted([int(g[i,j].floor()),int(g[i+1,j].floor())])
        for k in range(a+1,b+1):
            t=float((k-start[i,j])/delta[i,j])
            events.append((i,t,j,k))
    if not events:return vertices
    events.sort()
    if any(a[0]==b[0] and b[1]-a[1]<eps for a,b in zip(events,events[1:])):
        raise ValueError('Ambiguous corner crossing')
    pivots=torch.stack([x[i].lerp(x[i+1],t) for i,t,j,k in events])
    axis=[j for i,t,j,k in events]
    normal=torch.eye(3,dtype=x.dtype,device=x.device)[axis]
    for a,(i,t,j,k) in enumerate(events):pivots[a,j]=k*scale[j]
    roots=intersections(pair,pivots,normal,upper=upper,radius=radius,tol=1e-11).complete()
    walk=g.floor().long()
    out=[]
    q=0
    for i,vertex in enumerate(vertices[:-1]):
        out.append(vertex)
        cell=walk[i].clone()
        while q<len(events) and events[q][0]==i:
            _,t,j,k=events[q]
            v=roots[q].detach()/scale
            other=normal[q]==0
            if ((v[other]<=cell[other]+eps)|(v[other]>=cell[other]+1-eps)).any():
                raise ValueError('Corrector left the intended face')
            out.append(roots[q])
            cell[j]+=int(delta[i,j].sign())
            q+=1
        if not torch.equal(cell,walk[i+1]):raise ValueError('Cell walk changed')
    return torch.stack(out+[vertices[-1]])

@dataclass
class Chain:
    sol: object
    edges: torch.Tensor
    start:int
    stop:int
    tests:int
    @property
    def length(self):return self.stop-self.start

@torch.no_grad()
def replay(pair,c,n,sol,upper,*,center=None,allowed=None):
    """Correct the tangent predictions i -> i+1 and i+1 -> i in one batch.

    Both predictions must reproduce the opposite endpoint. Return the maximal
    contiguous run containing the requested center, measured in edges.
    """
    center=len(c)//2 if center is None else center
    valid=sol.valid if allowed is None else sol.valid & allowed
    p=sol.points.detach()
    tangent=sol.tangent*torch.sign((sol.tangent*n).sum(-1,keepdim=True))
    step=c.diff(dim=0).norm(dim=1)
    chord=p.diff(dim=0)
    direction=torch.nn.functional.normalize(chord,dim=1)
    edges=(valid[:-1]&valid[1:]&(chord.norm(dim=1)<=2.5*step)&
           ((direction*tangent[:-1]).sum(1)>.35)&((direction*tangent[1:]).sum(1)>.35))
    ids,=torch.where(edges)
    if len(ids):
        a=torch.cat((ids,ids+1))
        b=torch.cat((ids+1,ids))
        denom=(tangent[a]*n[b]).sum(1)
        length=((c[b]-p[a])*n[b]).sum(1)/denom
        pred=p[a]+tangent[a]*length[:,None]
        ok=(denom>.15)&(length*(b-a)>0)&((pred-p[b]).norm(dim=1)<=step[ids].repeat(2))
        j,=torch.where(ok)
        if len(j):
            trial=intersections(pair,c[b[j]],n[b[j]],initial=pred[j],upper=upper,motion='none')
            ok[j]=trial.valid&((trial.points-p[b[j]]).norm(dim=1)<1e-5)
        edges[ids]=ok.reshape(2,-1).all(0)
    left=right=center
    while left>0 and edges[left-1]:left-=1
    while right<len(edges) and edges[right]:right+=1
    return Chain(sol,edges,left,right,len(j) if len(ids) else 0)

class Branch:
    """Detach association. Never manufacture a bridge over a failed edge.

    The first accepted interval is clipped to original marks and locked.
    Future steps must reproduce it, including the two-way predictor tests.
    """
    def __init__(self,marks,normals,upper,speed,arm='cycle',subdivisions=4):
        if arm not in ('linked','free','linked2','linked8','linkedshape','single','cycle','cycle2','cycle8','cycle_shape','spatial'):raise ValueError(arm)
        self.m={'linked2':2,'linked8':8,'cycle2':2,'cycle8':8}.get(arm,subdivisions)
        self.c,self.n=refine(marks,normals,self.m)
        self.upper,self.speed,self.arm=upper,speed,arm
        self.guess=None
        self.target=marks
        self.interval=None
        self.one_seed=arm=='single'
        self.temporal=arm.startswith('cycle') or self.one_seed
        self.previous=None
    def loss(self,field,step):
        pair=core_pair(field,self.speed)
        c,n=self.c,self.n
        if self.one_seed and self.interval is None:
            from curve_single_seed import locate
            try:
                ctr,dirs=locate(pair,c[len(c)//2],n[len(n)//2],c[[0,-1]],n[[0,-1]],self.upper)
            except (RuntimeError,ValueError):
                return None,(0,0,-1,-1,0)
            # Frozen section orientations need to agree with the order of traversal.
            ref=torch.cat((ctr[1:2]-ctr[:1],ctr[2:]-ctr[:-2],ctr[-1:]-ctr[-2:-1]))
            c=ctr
            n=dirs*torch.sign((dirs*ref).sum(1,keepdim=True))
        mode='shape' if self.arm in ('linkedshape','cycle_shape') else 'section'
        sol=intersections(pair,c,n,upper=self.upper,initial=self.guess,motion=mode)
        valid=sol.valid.clone()
        if self.guess is not None and self.temporal:
            ids,=torch.where(valid)
            if len(ids):
                with torch.no_grad():
                    back=intersections(self.previous,c[ids],n[ids],upper=self.upper,
                              initial=sol.points.detach()[ids],motion='none')
                    valid[ids]&=back.valid&((back.points-self.guess[ids]).norm(dim=1)<1e-5)
        elif self.guess is not None and self.arm!='spatial':
            valid&=(sol.points.detach()-self.guess).norm(dim=-1)<.4
        tests=0
        if self.arm=='free':
            lo,hi=(0,len(c)-1) if sol.valid.all() else (0,0)
        else:
            conn=replay(pair,c,n,sol,self.upper,allowed=valid)
            lo,hi,tests=conn.start,conn.stop,conn.tests
        if self.interval is None and not self.one_seed and self.arm!='free':
            lo=((lo+self.m-1)//self.m)*self.m
            hi=(hi//self.m)*self.m
        if hi<=lo or ((self.interval is not None or self.one_seed) and (lo!=0 or hi!=len(c)-1)):
            return None,(len(c),int(valid.sum()),-1,-1,tests)
        if self.interval is None:
            self.interval=(lo,hi)
            self.c,self.n=c[lo:hi+1],n[lo:hi+1]
            if not self.one_seed:self.target=self.target[lo//self.m:hi//self.m+1]
            self.factor=self.target.diff(dim=0).norm(dim=1).sum()/(math.sqrt(2*math.pi)*3.)
        pred=sol.points[lo:hi+1]
        self.guess=pred.detach()
        if self.temporal:
            if hasattr(field,'grid'):
                with torch.no_grad():
                    prev=type(field)(field.grid.detach().clone(),field.spacing,cubic=field.cubic)
            else:
                prev=deepcopy(field).requires_grad_(False)
            self.previous=core_pair(prev,self.speed)
        cost=self.factor*curve_loss(pred,self.target.flip(0),sigma=3.)
        return cost,(len(c),int(valid.sum()),*self.interval,tests)
