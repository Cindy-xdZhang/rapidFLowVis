"""Seed-local PV continuation using the project's velocity_pair and pv_intersections."""
import numpy as np
from threading import Lock

from coreline_flow import region_reader

_trace_lock = Lock()
REASONS = {1:'迭代未收敛',2:'离开局部搜索范围',3:'局部无旋转特征值对',4:'速度对信号过弱',
           5:'平行条件退化',6:'截面与曲线相切',7:'校正停滞'}


class LocalField:
    """Tile the velocity grid with a halo for central derivatives at tile edges."""
    def __init__(self, shape, read, spacing):
        self.read = read
        self.spacing = spacing
        self.shape = shape
        self.tile = None

    def sample(self, xyz):
        import torch
        from pv_compare.batched_pv import GridField
        cells = (xyz.detach()/self.spacing).numpy()
        low = np.floor(cells.min(0)).astype(int)
        high = np.ceil(cells.max(0)).astype(int)
        if self.tile is None or (low < self.low).any() or (high > self.high).any():
            start = np.maximum(0,low-14)
            end = np.minimum(self.shape,high+15)
            self.low = np.where(start==0,0,start+2)
            self.high = np.where(end==self.shape,self.shape-1,end-3)
            self.origin = torch.as_tensor(start)*self.spacing
            data = self.read(start,end)
            grid = torch.from_numpy(data.astype(np.float64)).permute(2,1,0,3).contiguous()
            self.tile = GridField(grid,self.spacing)
        return self.tile.sample(xyz-self.origin)


def trace(field, i, seed, radius=4., extent=80., step=.4):
    """Find a swirling v || Jv root near the seed, then continue in both directions."""
    if not (0 < radius <= 16 and 1 <= extent <= 400 and .1 <= step <= 1):
        raise ValueError('请检查搜索半径、追踪长度或步长')
    seed = np.asarray(seed,float)
    if seed.shape!=(3,) or not np.isfinite(seed).all() or not field.inside(seed[None]).all():
        raise ValueError('种子位置无效')
    shape,read = region_reader(field,i)
    with _trace_lock:
        import torch
        from pv_compare.general_pv import pv_intersections, velocity_pair
        torch.set_num_threads(1)
        with torch.no_grad():
            h = float(min(field.spacing))
            origin = field.bounds[:,0]
            center = torch.tensor((seed-origin)/h, dtype=torch.double)
            upper = torch.tensor(np.ptp(field.bounds,axis=1)/h,dtype=torch.double)
            grid = LocalField(shape,read,torch.tensor(field.spacing/h,dtype=torch.double))
            pair = velocity_pair(grid,criterion='convective',swirl=True)

            def solve(x,n,distance):
                return pv_intersections(pair,x,n,bounds=(0,upper),motion='none',
                                        max_distance=distance,tolerance=1.e-8,relative_tolerance=1.e-6)

            # Multiple sections and initial guesses, without consulting any labels.
            axis = torch.eye(3,dtype=torch.double)
            offsets = torch.cartesian_prod(*([torch.arange(-2,3,dtype=torch.double)]*3))
            offsets = offsets[offsets.norm(dim=1)<=2] * (radius*.45)
            starts = center[None]+offsets
            starts = starts[((starts>=0)&(starts<=upper)).all(1)]
            sol = solve(starts.repeat_interleave(3,0),axis.repeat(len(starts),1),radius)
            dist = (sol.points-center).norm(dim=1)
            valid = sol.valid & (dist<=radius)
            if not valid.any():
                counts = torch.bincount(sol.status,minlength=8)
                reason = REASONS[int(counts[1:].argmax())+1] if counts[1:].sum() else '解在搜索半径外'
                raise ValueError('附近未找到满足旋转判据的平行向量根。主要原因：'+reason+'。可换种子或增大半径。')
            index = int(torch.where(valid,dist,torch.inf).argmin())
            root, tangent = sol.points[index],sol.tangent[index]
            # Move the transverse plane toward the seed to refine closest approach.
            for _ in range(4):
                refined = solve(center[None],tangent[None],radius) if (root-center).norm()<.1 else pv_intersections(
                    pair,center[None],tangent[None],initial=root[None],bounds=(0,upper),motion='none',
                    max_distance=radius,tolerance=1.e-8,relative_tolerance=1.e-6)
                if not refined.valid[0] or (refined.points[0]-center).norm()>=(root-center).norm():
                    break
                root,tangent=refined.points[0],refined.tangent[0]

            def follow(sign):
                t=tangent*sign
                p=root
                path=[p]
                length=0.
                for _ in range(1100):
                    ds=min(step,extent-length)
                    if ds<1.e-5:
                        return path,'长度上限'
                    for _ in range(6):
                        pred=p+t*ds
                        if (pred<0).any() or (pred>upper).any():
                            reason='到达边界'
                        else:
                            res=solve(pred[None],t[None],ds)
                            if not res.valid[0]:
                                reason=REASONS[int(res.status[0])]
                            else:
                                q,tn=res.points[0],res.tangent[0]
                                if tn@t<0:
                                    tn=-tn
                                advance=float((q-p).norm())
                                if tn@t>.7 and (q-p)@t>1.e-6 and length+advance<=extent+1.e-5:
                                    length+=advance
                                    path.append(q)
                                    p,t=q,tn
                                    if len(path)>9 and (p-root).norm()<.65*step and t@(sign*tangent)>.8:
                                        return path,'闭合'
                                    break
                                reason='曲率过大' if length+advance<=extent else '长度上限'
                        ds*=.5
                    else:
                        return path,reason
                return path,'步数上限'

            left,lstop=follow(-1)
            if lstop=='闭合':
                points=left
                rstop=lstop
            else:
                right,rstop=follow(1)
                points=right if rstop=='闭合' else left[::-1]+right[1:]
            if len(points)<2:
                raise ValueError('找到了平行根，但双向延拓失败：'+lstop+' / '+rstop)
            curve=torch.stack(points)
            v,w,ok=pair(curve)
            sv=torch.linalg.svdvals(torch.stack((v,w),dim=2))
            residual=float((sv[:,1]/sv[:,0]).max())
            if not ok.all() or not np.isfinite(residual) or residual>1.e-6:
                raise ValueError('候选线未通过平行向量残差检查')
            xyz=np.clip(origin+h*curve.numpy(),field.bounds[:,0],field.bounds[:,1])
            return dict(points=xyz.tolist(),distance=float((root-center).norm()),residual=residual,
                        length=float(np.linalg.norm(np.diff(xyz,axis=0),axis=1).sum()/h),
                        stops=[lstop,rstop],h=h,root=(origin+h*root.numpy()).tolist())
