"""Background snapshots, validation, diagnostics and downloads for observer plugins."""
import hashlib
import json
import logging
from pathlib import Path
import tempfile
from threading import Lock, Thread
import time

import numpy as np

from coreline_observer import Pending
from rapidflowvis.fields import digest as cached_sha
from rapidflowvis.registry import VectorDownload
from rapidflowvis.reference import digest

FILE = 'relative_velocity.npy'


def checked(path, expected, shape):
    try:
        stat = path.stat()
        if not expected or cached_sha(path, stat.st_size, stat.st_mtime_ns) != expected:
            return False
        a = np.load(path, mmap_mode='r', allow_pickle=False)
        return a.shape == (*shape[::-1],3) and a.dtype == np.dtype('float32')
    except (OSError, ValueError, EOFError):
        return False


def metadata(folder):
    try:
        info = json.loads((folder/'generation.json').read_text(encoding='utf-8-sig'))
        if isinstance(info, dict) and isinstance(info.get('files'),dict):
            return info
    except (OSError, ValueError):
        pass
    return {}


def sources(raw, ids):
    paths = [raw.series[j] for j in ids] if raw.series else [raw.path]
    stats = []
    for p in paths:
        st = p.stat()
        stats.append([str(p.resolve()),st.st_size,st.st_mtime_ns])
    return stats


def version(info):
    return hashlib.sha256(json.dumps(info,sort_keys=True).encode()).hexdigest()[:24]


class SnapshotService:
    def __init__(self, host, solver):
        self.host = host
        self.solver = solver
        self.cache = host.path('observer_cache') or host.cache/'observed'
        self.lock = Lock()
        self.running = None
        self.errors = {}
        self.progress = 0

    def cached(self, field, target, info, address, expected=None):
        raw = field.raw
        meta = metadata(target)
        sha = meta.get('files',{}).get(FILE)
        info.update(address=address,expected=expected)
        if meta.get('address')==address and checked(target/FILE,sha,raw.shape):
            return target/FILE,dict(**info,origin='cache',verified=sha==expected if expected else None,
                                    seconds=meta.get('seconds'))
        return target,dict(**info,origin='missing',verified=None)

    def _start(self, field, i, target, info):
        if self.host.dataset and self.cache.is_relative_to(self.host.dataset):
            raise ValueError('observer_cache 应独立于原始数据集')
        key = info['address']
        with self.lock:
            if key in self.errors:
                raise ValueError(self.errors[key])
            if not self.running:
                # A worker may have published its result between locate and this lock.
                meta = metadata(target)
                if meta.get('address')==key and checked(target/FILE,meta['files'].get(FILE),field.shape):
                    return target/FILE
                self.progress = 0
                self.running = (key,field.flow,i)
                Thread(target=self._build,args=(field,i,target,info),daemon=True).start()
            active,flow,index = self.running
            wait = '等待上一个任务 · ' if active!=key else ''
            raise Pending(f'{wait}{self.label} · {flow} 第 {index} 帧 · {self.progress}%')

    def _build(self, field, i, target, info):
        key = info['address']
        def progress(done):
            self.progress = min(99, int(100*done/field.shape[0]))
        try:
            start = time.monotonic()
            result,threads = self.solver.run(field.raw,i,field.options,progress)
            if sources(field.raw,info['inputs']) != info['source']:
                raise ValueError('求解期间原始文件发生变化，请重新加载流场')
            target.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(dir=target) as tmp:
                tmp = Path(tmp)
                np.save(tmp/FILE,result)
                sha = digest(tmp/FILE)
                meta = dict(info,origin='cache',files={FILE:sha},velocity_definition='v-u',
                            verified=sha==info['expected'] if info['expected'] else None,
                            seconds=round(time.monotonic()-start,3),threads=threads)
                (tmp/'generation.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')
                # Publish metadata last. Never replace an archive or a legacy result.
                if not checked(target/FILE,sha,field.shape):
                    (tmp/FILE).replace(target/FILE)
                (tmp/'generation.json').replace(target/'generation.json')
        except Exception as e:
            logging.exception('%s %s snapshot %d',self.label,field.flow,i)
            with self.lock:
                self.errors[key] = f'{self.label} 求解失败 · {e or type(e).__name__}'
        finally:
            with self.lock:
                self.running = None

    def snapshot(self, field, i):
        path,info = self.locate(field,i)
        if info['origin']=='missing':
            path = self._start(field,i,path,info)
        grid = np.load(path,mmap_mode='r',allow_pickle=False)
        return tuple(grid[...,k] for k in range(3))

    def inventory(self,descriptor,flow,raw,i):
        """Explicitly discover compatible results without starting any workers.

        Metadata only suggests parameters. Re-resolve each candidate with the
        provider's own source identity, time, engine and file validation rules.
        """
        root = self.cache/descriptor['package']/version(flow)/f'frame_{i:03d}'
        candidates = [None]  # Include the provider's default archive, if any.
        for folder in sorted(root.glob('*')):
            meta = metadata(folder)
            if (meta.get('flow')!=flow or meta.get('index')!=i or
                    meta.get('velocity_definition')!='v-u'):
                continue
            candidates.append(meta.get('radius' if descriptor.get('legacyRadius') else 'options'))
        found = []
        seen = set()
        for params in candidates:
            try:
                field = self.field(flow,raw,params,'relative')
                if field.options in seen:
                    continue
                seen.add(field.options)
                _,info = self.locate(field,i)
            except (ValueError,TypeError,OverflowError,OSError):
                continue
            if info['origin']!='missing':
                found.append({k:info[k] for k in ('radius','options','origin') if k in info})
        return dict(results=found)

    def handle(self, descriptor, action, body):
        if action not in ('status','run','prepare','retry','export','inventory'):
            raise ValueError(f'未知的 {self.label} 操作')
        key = body['key']
        row = self.host.record(key)
        if row['steady'] and action=='status':
            return dict(available=False)
        if action=='prepare' and 'target' in body:
            key = body['target']
            if self.host.record(key)['flow']!=row['flow']:
                raise ValueError('只能批量计算当前流场')
        if row['steady']:
            raise ValueError('需要非定常流场')
        raw,i = self.host.flow.velocity(key)
        if action=='inventory':
            return self.inventory(descriptor,row['flow'],raw,i)
        field = self.field(row['flow'],raw,self.parameters(body),'relative')
        if action=='retry':
            _,info = self.locate(field,i)
            with self.lock:
                self.errors.pop(info.get('address'),None)
        if action=='export' and body.get('source') not in ('relative','observer'):
            raise ValueError('请选择导出 u 或 v−u')
        info = None
        if action=='prepare':
            path,info = self.locate(field,i)
            if info['origin']=='missing':
                self._start(field,i,path,info)
        elif action!='status':
            values = field.snapshot(i)
            if action=='export':
                name = body['source']
                if name=='observer':
                    values = self.field(field.flow,field.raw,field.options,'observer').snapshot(i)
                _,info = self.locate(field,i)
                return VectorDownload(self.download_name(name,i,info),values)
        if info is None or info['origin']=='missing':
            _,info = self.locate(field,i)
        status = {k:info[k] for k in ('index','time','radius','scheme','inputs','times','shape',
                                      'options','sameGrid','origin','verified','engine','seconds') if k in info}
        with self.lock:
            status.update(available=True,ready=info['origin']!='missing',
                          error=self.errors.get(info.get('address')))
        if action in ('run','retry'):
            status['probe'] = sample_probe(field,i,body)
        return status


def sample_probe(field, i, body):
    """Report the observer decomposition at a single point for solver checks."""
    point = np.asarray(body.get('probe',field.bounds.mean(axis=1)),dtype=float)
    if point.shape!=(3,) or not field.inside(point[None,:])[0]:
        raise ValueError('探针超出流场范围')
    v = field.raw.sample(i,point[None,:])[0]
    w = field.sample(i,point[None,:])[0]
    return dict(point=point.tolist(),v=v.tolist(),u=(v-w).tolist(),relative=w.tolist())
