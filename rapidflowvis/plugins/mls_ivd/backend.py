"""MLS provider. Sparse display samples use the very same lattice as the volume."""
from dataclasses import asdict, replace
from functools import lru_cache

import numpy as np

from coreline_observer import ObservedField
from rapidflowvis.observer_service import SnapshotService, sources, version
from rapidflowvis.reference import stencil
from rapidflowvis.plugins.mls_ivd.solver import Solver, offsets, parse, weights


class MLSField(ObservedField):
    def region_reader(self,i):
        """Solve only PV stencils or continuation tiles, including their halos."""
        _,info = self.provider.locate(self,i)
        if info['origin']!='missing':
            return None
        solver = self.provider.solver
        frame = solver.frame(self.raw,i)
        nx,ny,_ = self.shape
        def read(start,stop):
            x,y,z = [np.arange(a,b,dtype=np.int64) for a,b in zip(start,stop)]
            ids = (z[:,None,None]*ny+y[None,:,None])*nx+x[None,None,:]
            w = solver.solve(frame,self.options,ids).reshape(*ids.shape,3)
            if self.source=='relative':
                return w
            region = tuple(slice(a,b) for a,b in zip(start[::-1],stop[::-1]))
            return frame.v[region]-w
        return read

    def sample_sparse(self,i,points):
        _,info = self.provider.locate(self,i)
        if info['origin']!='missing':
            return super().sample_sparse(i,points)
        # Solve each contributing vertex once, then interpolate as Field.sample does.
        grid = np.clip((points-self.bounds[:,0])/self.spacing,0,np.array(self.shape)-1)
        lower = np.floor(grid).astype(np.int64)
        fraction = grid-lower
        corners = np.indices((2,)*3).reshape(3,8).T
        alpha = np.prod(np.where(corners,fraction[:,None,:],1-fraction[:,None,:]),axis=2)
        row,col = np.nonzero(alpha)
        xyz = lower[row]+corners[col]
        indices = np.ravel_multi_index(tuple(xyz.T[::-1]),self.shape[::-1])
        ids,reverse = np.unique(indices,return_inverse=True)
        solver = self.provider.solver
        frame = solver.frame(self.raw,i)
        parts = []
        for start in range(0,len(ids),65536):
            parts.append(solver.solve(frame,self.options,ids[start:start+65536]))
        w = np.zeros_like(grid)
        np.add.at(w,row,np.concatenate(parts)[reverse]*alpha[row,col,None])
        return w if self.source=='relative' else self.raw.sample(i,points)-w


class Plugin(SnapshotService):
    label = 'MLS · IVD'

    def __init__(self,host):
        super().__init__(host,Solver(host))

    def parameters(self,body):
        return parse(body.get('options'))

    def download_name(self,name,i,info):
        return f"mls-ivd-{name}-{i}-{info['address']}"

    def field(self,flow,raw,options=None,source='relative'):
        if len(raw.times)<2 or min(raw.shape)<3:
            raise ValueError('MLS · IVD 需要至少两个时刻、各方向至少 3 个网格点')
        return self._field(flow,raw,parse(options),source)

    @lru_cache(maxsize=36)
    def _field(self,flow,raw,options,source):
        return MLSField(self,flow,raw,options,source)

    def locate(self,field,i):
        raw = field.raw
        ids,scheme = stencil(raw.times,i)
        info = dict(index=i,flow=field.flow,time=float(raw.times[i]),options=asdict(field.options),
                    scheme=scheme,inputs=list(ids),times=[float(raw.times[j]) for j in ids],
                    shape=list(raw.shape),bounds=raw.bounds.tolist(),source=sources(raw,ids),
                    engine=self.solver.engine,implementation=self.solver.identity,revision=1)
        address = version(info)
        folder = self.cache/'mls-ivd'/version(field.flow)/f'frame_{i:03d}'/address
        return self.cached(field,folder,info,address)

    def handle(self,descriptor,action,body):
        if action!='probe':
            return super().handle(descriptor,action,body)
        key = body['key']
        raw,i = self.host.flow.velocity(key)
        s = self.parameters(body)
        field = self.field(self.host.record(key)['flow'],raw,s)
        point = np.asarray(body.get('probe',raw.bounds.mean(axis=1)),dtype=float)
        if point.shape!=(3,) or not field.inside(point[None,:])[0]:
            raise ValueError('探针超出流场范围')
        center = np.clip(np.rint((point-raw.bounds[:,0])/raw.spacing).astype(int),0,np.array(raw.shape)-1)
        at = tuple(center[::-1])
        node = [np.ravel_multi_index(at,raw.shape[::-1])]
        frame = self.solver.frame(raw,i)
        full = replace(s,samples=0)
        delta = offsets(full)
        frame.check(full,delta)
        _,col,_,length,w = weights(frame,s,center[None,:],delta)
        gain,decay = frame.scales(s)
        # Separate the effect of IVD barriers from ordinary spatial falloff.
        spatial = np.exp(-decay*length**2)
        def effective(a):
            return float(a.sum()**2/(a@a))
        v = frame.v[at].astype(float)
        result = self.solver.solve(frame,s,node)[0].astype(float)
        exact = result if len(offsets(s))==len(delta) else self.solver.solve(frame,full,node)[0]
        return dict(point=(frame.bounds[:,0]+center*raw.spacing).tolist(),ivd=float(frame.guide[at]),
                    weight=float(decay),gain=float(gain),count=len(w),used=int((col<len(offsets(s))).sum()),
                    effective=effective(w),spatial=effective(spatial),half=int((w>=.5).sum()),
                    rms=float(np.sqrt(np.average(length**2,weights=w))),
                    v=v.tolist(),u=(v-result).tolist(),relative=result.tolist(),
                    fullU=(v-exact).tolist(),delta=float(np.linalg.norm(exact-result)))
