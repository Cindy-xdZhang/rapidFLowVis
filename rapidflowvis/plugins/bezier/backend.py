"""Reference pvBezier projection clipping and original local octree readout."""
from rapidflowvis.sections import SectionPlugin, number


class Plugin(SectionPlugin):
    def solve(self,descriptor,grid,h,q,n,opts):
        from pv_compare.batched_pv import GridField
        from pv_compare.bezier.readout import clip
        depth=number(opts,'depth',3,0,5,True)
        points,stats,detail=clip(grid,GridField(grid,h,cubic=True),q,n,
                                 depth=depth,radius=number(opts,'radius',4,.25,6))
        info={'求根面数':stats['faces'],'面根':stats['roots'],'线段':len(detail['segments']),
              '未决单元':stats.get('unresolved',stats['ambiguous'])}
        return points,info,detail['segments'] if opts.get('segments',True) else None
