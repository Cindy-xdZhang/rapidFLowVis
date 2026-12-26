"""Run the project operators on identical physical sections, with optional backward."""
from rapidflowvis.sections import SectionPlugin, number


class Plugin(SectionPlugin):
    def solve(self,descriptor,grid,h,q,n,opts):
        import torch
        from pv_compare.batched_pv import GridField
        from pv_compare.general_pv import velocity_pair, pv_intersections
        from pv_compare.dpv_lab.operators import intersections, LEVEL
        method=descriptor['method']
        grad=bool(opts.get('gradient',True))
        grid.requires_grad_(grad)
        radius=number(opts,'radius',4,.25,6)
        info={}
        if method in ('axis','convective','vorticity'):
            field=GridField(grid,h,cubic=True)
            motion=opts.get('motion','section') if grad else 'none'
            if motion not in ('none','section','shape','normal'):
                raise ValueError('未知的求导方式')
            if method=='vorticity':
                pair=velocity_pair(field,criterion=method,swirl=True)
                sol=pv_intersections(pair,q,n,bounds=(0,field.high*h),max_distance=radius,
                                     tolerance=1.e-9,relative_tolerance=1.e-9,motion=motion)
            else:
                from pv_compare import pv5
                # sections() already divides by the local reference RMS speed.
                pair=pv5.core_pair(field,1.,chart=method)
                sol=pv5.intersections(pair,q,n,upper=field.high*h,radius=radius,motion=motion)
            if sol.valid.any():
                info['最小横截度']=float(sol.transverse[sol.valid].min().detach())
        else:
            level=number(opts,'level',LEVEL[method],1,5 if method in ('interval','guarded') else 8,True)
            depth=number(opts,'depth',3,0,5,True)
            sol=intersections(grid,h,q,n,method=method,level=level,depth=depth,radius=radius,
                              exhaustive=bool(opts.get('exhaustive',False)))
            info['未决单元']=sol.details['unresolved']
            if sol.valid.any():
                info['最小条件比']=float(sol.conditioning[sol.valid].min().detach())
        if grad and sol.valid.any():
            loss=.5*(sol.points[sol.valid]-q[sol.valid]).square().sum(1).mean()
            derivative,=torch.autograd.grad(loss,grid)
            if not torch.isfinite(derivative).all():
                raise ValueError('梯度含非有限值，请调整截面或降低搜索半径')
            info['损失 / h²']=float(loss.detach())
            info['速度梯度范数']=float(derivative.norm())
        return sol.points.detach().numpy(),info,None
