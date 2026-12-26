"""Shared physical sections, local stencil and display protocol for PV plugins."""
import time
import math
import numpy as np

from coreline_flow import region_reader


def number(options, key, default, low, high, integer=False):
    v=float(options.get(key,default))
    if not low<=v<=high or (integer and not v.is_integer()):
        raise ValueError(f'{key} 超出允许范围 {low}–{high}')
    return int(v) if integer else v


def sections(field, index, point, normal, opts):
    import torch
    c=np.asarray(point,dtype=float)
    n=np.asarray(normal,dtype=float)
    if (c.shape!=(3,) or n.shape!=(3,) or not np.isfinite(c).all() or
        not np.isfinite(n).all() or not 1.e-12<np.linalg.norm(n)<1.e12):
        raise ValueError('截面中心或法向无效')
    n=n/np.linalg.norm(n)
    spacing=field.spacing
    h=float(min(spacing))
    lower,upper=field.bounds.T
    if not field.inside(c[None])[0]:
        raise ValueError('查询中心超出速度场')
    r=number(opts,'radius',4,.25,6)
    count=number(opts,'count',9,1,31,True)
    step=number(opts,'step',1,.1,2)
    offsets=(np.arange(count)-(count-1)/2)*step
    centers=c+offsets[:,None]*h*n
    good=field.inside(centers)
    centers=centers[good]
    if not len(centers):raise ValueError('截面均在流场外')
    # 3 extra nodes cover cubic interpolation and positive faces on the ROI rim.
    start=np.maximum(0,np.floor((centers.min(0)-r*h-lower)/spacing).astype(int)-3)
    stop=np.minimum(field.shape,np.ceil((centers.max(0)+r*h-lower)/spacing).astype(int)+4)
    _,read=region_reader(field,index)
    v=read(start,stop).transpose(2,1,0,3)
    v=np.ascontiguousarray(v,dtype=np.float64)
    scale=float(np.sqrt(np.mean(v*v)))
    if not math.isfinite(scale) or scale<=0:
        raise ValueError('查询范围内速度为零或含非有限值')
    origin=lower+start*spacing
    q=torch.from_numpy((centers-origin)/h)
    normals=torch.from_numpy(np.tile(n,(len(centers),1)))
    return torch.from_numpy(v/scale),torch.from_numpy(spacing/h),q,normals,origin,h,scale


class SectionPlugin:
    def __init__(self, host):
        self.host=host

    def handle(self, descriptor, action, body):
        if action!='run':raise ValueError('未注册的操作')
        opts=body['params']
        if not isinstance(opts,dict):raise ValueError('参数格式无效')
        field,i=self.host.flow.velocity(body['key'],opts.get('source','raw'),
                                        observer_radius=body.get('observerRadius'), observer=body.get('observer'))
        with self.host.compute:
            import torch
            torch.set_num_threads(1)
            started=time.perf_counter()
            grid,spacing,q,n,origin,h,scale=sections(field,i,body['point'],body['normal'],opts)
            points,diagnostics,segments=self.solve(descriptor,grid,spacing,q,n,opts)
            mask=np.isfinite(points).all(1)
            centers=origin+h*q.numpy()
            result=[(origin+h*p).tolist() if ok else None for p,ok in zip(points,mask)]
            stats={'有效截面':f'{int(mask.sum())} / {len(q)}','耗时 ms':round((time.perf_counter()-started)*1000,2)}
            stats.update(diagnostics)
            if mask.any():
                stats['平均偏移 / h']=round(float(np.linalg.norm(points[mask]-q.numpy()[mask],axis=1).mean()),5)
            return dict(stats=stats,points=result,centers=centers.tolist(),normal=n[0].tolist(),h=h,
                        velocityRms=scale,segments=(origin+h*segments).tolist() if segments is not None else [],
                        message='' if mask.any() else '没有检出有效交点。请调整查询中心、法向或搜索半径。')
