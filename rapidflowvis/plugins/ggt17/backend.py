"""GGT17 reference frame provider and archive compatibility."""
from functools import lru_cache
from pathlib import Path

import numpy as np

from coreline_observer import ObservedField
from rapidflowvis.observer_service import FILE, SnapshotService, checked, metadata, sources, version
from rapidflowvis.plugins.ggt17.solver import Solver, stencil

DEFAULT = 11


class Plugin(SnapshotService):
    label = 'GGT17'

    def __init__(self, host):
        super().__init__(host,Solver(host))

    def parameters(self, body):
        return body.get('observerRadius')

    def download_name(self, name, i, info):
        return f"ggt17-{name}-{i}-r{info['radius']}"

    @lru_cache(maxsize=36)
    def field(self, flow, raw, radius=None, source='relative'):
        if radius is None:
            radius = DEFAULT
        if type(radius) is not int or not 1 <= radius <= 32:
            raise ValueError('GGT17 邻域半径必须为 1–32 的整数')
        if len(raw.times)<2 or min(raw.shape)<2:
            raise ValueError('GGT17 需要至少两个时刻的三维速度网格')
        return ObservedField(self,flow,raw,radius,source)

    @lru_cache(maxsize=16)
    def records(self, flow, raw):
        by_time = {}
        if self.host.dataset:
            for row in self.host.records.values():
                if row['flow']==flow:
                    try:
                        by_time[raw.match(row)] = row
                    except ValueError:
                        continue
        return by_time

    def locate(self, field, i):
        raw,flow,r = field.raw,field.flow,field.options
        ids,scheme = stencil(raw.times,i)
        row = self.records(flow,raw).get(i)
        same_grid = not row or tuple(row['shape_xyz'])==tuple(raw.shape)
        expected = None
        if row and same_grid and r==DEFAULT:
            expected = self.host.hashes.get(row.get('folder','')+'/'+FILE)
        info = dict(index=i,flow=flow,time=float(raw.times[i]),radius=r,scheme=scheme,
                    inputs=list(ids),times=[float(raw.times[j]) for j in ids],
                    shape=list(raw.shape),bounds=raw.bounds.tolist(),sameGrid=same_grid)
        if expected:
            for root in self.host.field_roots:
                path = root/flow/f"frame_{row['index']:03d}"/FILE
                if checked(path,expected,raw.shape):
                    return path,dict(**info,origin='archive',verified=True)
        files = sources(raw,ids)
        if expected:
            # Older caches had no source signature. They must match the manifest.
            folder = self.cache/flow/f'frame_{i:03d}'
            meta = metadata(folder)
            legacy = [[Path(p).name,size,stamp] for p,size,stamp in files]
            if (meta.get('flow')==flow and meta.get('index')==i
                    and isinstance(meta.get('time'),(float,int)) and np.isclose(meta['time'],raw.times[i])
                    and meta.get('velocity_definition')=='v-u'
                    and isinstance(meta.get('observer'),dict)
                    and meta['observer'].get('NeighborhoodU')==DEFAULT
                    and meta.get('source',legacy)==legacy
                    and checked(folder/FILE,expected,raw.shape)):
                return folder/FILE,dict(**info,origin='legacy',verified=True)
        engine = self.solver.select(scheme)
        identity = self.solver.identity(engine)
        info.update(engine=engine,implementation=identity,source=files,revision=1)
        address = version(info)
        # Folder names never interpolate paths from the browser or raw_files keys.
        target = self.cache/'ggt17'/version(flow)/f'frame_{i:03d}'/f'r{r}-{address}'
        return self.cached(field,target,info,address,expected)
