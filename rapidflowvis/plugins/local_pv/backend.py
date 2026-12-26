"""Original real-eigenvalue residual on local SIRENs and both grid samplers."""
from rapidflowvis.sections import SectionPlugin, number


class Plugin(SectionPlugin):
    def solve(self, descriptor, grid, h, q, n, opts):
        import torch
        from pv_compare.batched_pv import GridField, intersections
        method=descriptor['method']
        neural=method in ('a','a-low')
        grad=bool(opts.get('gradient',True))
        radius=number(opts,'radius',4,.25,6)
        high=(torch.tensor(grid.shape[:3])-1)*h
        stats={}
        if neural:
            from pv_compare.local_inr import SEED, train
            steps=number(opts,'steps',800,10,2500,True)
            axes=[torch.arange(size)*spacing for size,spacing in zip(grid.shape,h)]
            coords=torch.cartesian_prod(*axes)
            order=torch.randperm(len(coords),generator=torch.Generator().manual_seed(SEED))
            with torch.random.fork_rng(devices=[]):
                model,loss=train(axes,coords,grid,order,method=='a-low',steps,1024)
            field=model.double().eval()
            variables=tuple(field.parameters())
            stats={'拟合步数':steps,'末批归一化 MSE':float(loss)}
        else:
            grid.requires_grad_(grad)
            field=GridField(grid,h,cubic=method=='b-cubic')
            variables=(grid,)
        points,valid=intersections(field,q,n,high,backward=grad,radius=radius)
        if grad and valid.any():
            loss=.5*(points[valid]-q[valid]).square().sum(1).mean()
            derivatives=torch.autograd.grad(loss,variables)
            norm=sum(d.square().sum() for d in derivatives).sqrt()
            if not torch.isfinite(norm):
                raise ValueError('梯度含非有限值，请调整查询位置')
            stats['损失 / h²']=float(loss.detach())
            stats['网络梯度范数' if neural else '速度梯度范数']=float(norm)
        return points.detach().numpy(),stats,None
