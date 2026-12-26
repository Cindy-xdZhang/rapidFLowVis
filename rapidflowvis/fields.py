"""Read-only frame inventory and shared numerical services for the workbench."""
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import sys
import secrets
import threading
import tempfile

import numpy as np
from coreline_flow import FlowTools, Field, DEFAULT_FILES, palettes, ACCELERATE, prepare_mapping
from .registry import Registry
from .planar import Planar, DoubleGyre

BASE = Path(__file__).resolve().parent
NAMES = dict(gyre2d='双涡 · 二维非定常示例',cylinder3d='Cylinder Re160', halfcylinderRe320='Cylinder Re320',
             halfcylinderRe640='Cylinder Re640', deltaWing_resampled='Delta wing',
             SquareCylinder='Square cylinder', tornado3d='Steady tornado', vortex='螺旋涡 · 示例场',drift='平移涡 · 非定常示例场')


@lru_cache(maxsize=256)
def digest(path,size,mtime):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


class Vortex(Field):
    """Built-in analytic field for a no-FMT installation and solver smoke tests."""
    def __init__(self):
        self.shape=(49,41,33)
        self.times=np.array([0.])
        self.bounds=np.array([[-3.,3.],[-2.5,2.5],[-2.,2.]])
        self.spacing=np.full(3,.125)
        self.accelerated=ACCELERATE
        z,y,x=np.mgrid[-2.:2.:33j,-2.5:2.5:41j,-3.:3.:49j]
        r=(x-.031)**2+(y+.043)**2
        a=np.exp(-r/1.8)
        self.grid=tuple(np.ascontiguousarray(v,dtype='f4') for v in
                        (-(y+.043)*a,(x-.031)*a,.3+.08*a))
        for v in self.grid:
            v.flags.writeable=False
        curl=np.stack([np.gradient(self.grid[2],.125,axis=1),-np.gradient(self.grid[2],.125,axis=2),
                       np.gradient(self.grid[1],.125,axis=2)-np.gradient(self.grid[0],.125,axis=1)])
        self.ivd=np.linalg.norm(curl-curl.mean(axis=(1,2,3),keepdims=True),axis=0)

    def snapshot(self,i):
        return self.grid


class DriftingVortex(Field):
    """An unsteady demo defined by v(x,t) = c + f(x-c t)."""
    def __init__(self):
        self.shape=(33,25,21)
        self.times=np.linspace(-.4,.4,5)
        self.bounds=np.array([[-2.,2.],[-1.5,1.5],[-1.25,1.25]])
        self.spacing=np.full(3,.125)
        self.accelerated=ACCELERATE
        self.series=None
        self.path=Path(__file__)  # cache identity of this analytic field

    def _read_snapshot(self,i):
        z,y,x=np.mgrid[-1.25:1.25:21j,-1.5:1.5:25j,-2.:2.:33j]
        x-=.5*self.times[i]
        y+=.2*self.times[i]
        a=np.exp(-.9*x*x-1.1*y*y-.4*z*z)
        fields=(.5-1.1*y*a,-.2+.9*x*a,.14+.1*a)
        data=tuple(np.ascontiguousarray(v,dtype='f4') for v in fields)
        for v in data:v.flags.writeable=False
        return data


class Flows(FlowTools):
    demo=None
    drift=None
    def load(self, flow):
        if flow in self.planar:return self.planar[flow]
        if self.demo is not None and flow=='vortex':return self.demo
        if self.drift is not None and flow=='drift':return self.drift
        return super().load(flow)


class Host:
    def __init__(self, base, config):
        self.config,self.base=config,Path(base)
        self.cache=self.path('drafts','tmp/rapidflowvis' if not config.get('dataset') else 'tmp/coreline_demo')
        self.dataset=self.path('dataset')
        if self.dataset==self.cache:
            raise ValueError('草稿目录必须独立于数据集')
        self.cache.mkdir(parents=True,exist_ok=True)
        self.token=secrets.token_urlsafe(32)
        self.compute=threading.Lock()
        self.ivd_lock=threading.Lock()
        if self.path('fmt_root') and str(self.path('fmt_root')) not in sys.path:
            # FMT is only needed by the optional annotation plugin.
            sys.path.append(str(self.path('fmt_root')))
        if ACCELERATE:
            threading.Thread(target=prepare_mapping,daemon=True).start()
        raw=self.path('raw_root','data/flowData3D')
        paths={k:raw/v for k,v in DEFAULT_FILES.items()}
        extras={k:self.resolve(v) for k,v in config.get('raw_files',{}).items()}
        paths.update(extras)
        self.ivd_roots=self.paths('ivd_roots')
        self.derived=self.cache/'derived-ivd'
        self.hashes={}
        self.records={}
        self.maps=palettes(self.path('colormaps','assets/colorMaps'))
        self.field_roots=[]
        if self.dataset:
            root=self.dataset
            doc=json.loads((root/'dataset.json').read_text(encoding='utf-8-sig'))
            split=json.loads((root/'default_split.json').read_text(encoding='utf-8-sig'))
            roles={k:role for role in ('train','test','unused') for k in split[role]}
            self.hashes=doc['files_sha256']
            self.version=doc['version']
            self.records={f['key']:dict(f,role=roles[f['key']],name=NAMES.get(f['flow'],f['flow']))
                          for f in doc['frames']}
            fields=[root/'frames',self.path('fields',root/'frames')]
            self.ivd_roots=list(dict.fromkeys(fields+self.ivd_roots))
            self.field_roots=fields
        else:
            self.version='RapidFlowVis'
        self.flow=Flows(paths,self.record)
        self.flow.planar={}
        if not self.records:
            if extras:
                for name in extras:
                    self.add_field(name,self.flow.load(name))
            else:
                self.flow.demo=Vortex()
                self.add_field('vortex',self.flow.demo)
                self.flow.drift=DriftingVortex()
                self.add_field('drift',self.flow.drift)
                demo=self.cache/'demo'/'vortex'/'frame_000'
                demo.mkdir(exist_ok=True,parents=True)
                np.save(demo/'ivd.npy',self.flow.demo.ivd)
                self.ivd_roots.insert(0,self.cache/'demo')
        planar=config.get('flows2d',{})
        for name,path in planar.items():
            if name in paths or any(row['flow']==name for row in self.records.values()):
                raise ValueError('二维场名称已占用 '+name)
            self.flow.planar[name]=Planar(self.resolve(path))
        if (config.get('include_2d_demo',not (extras or planar)) and 'gyre2d' not in self.flow.planar
                and not any(row['flow']=='gyre2d' for row in self.records.values())):
            self.flow.planar['gyre2d']=DoubleGyre()
        for name,field in self.flow.planar.items():
            self.add_field(name,field)
        self.plugins=Registry(self,[BASE/'plugins',*self.paths('plugin_dirs')])
        if any(not f['steady'] and f.get('dimension')!=2 for f in self.records.values()):
            self.flow.observers=self.plugins.observers
            self.flow.observed=self.plugins.service('observer')

    def add_field(self,name,field,title=None):
        for i,t in enumerate(field.times):
            key=f'{name}:{i}'
            self.records[key]=dict(key=key,name=title or NAMES.get(name,name),role='unused',flow=name,index=i,
                time=float(t),dimension=getattr(field,'dimension',3),steady=len(field.times)==1,shape_xyz=list(field.shape),h=float(min(field.spacing)),
                bounds_xyz=field.bounds.tolist(),spacing_xyz=field.spacing.tolist(),velocity_definition='v',
                ivd_threshold=.65 if field in (self.flow.demo,self.flow.drift) else None)

    def import_planar(self, stream, size, title):
        """Stream to an isolated local temporary file. Never accept a client path."""
        if not 0<size<=512*1024**2:
            raise ValueError('临时导入支持 512 MiB 以内的文件，大文件请配置 [flows2d]')
        directory=tempfile.TemporaryDirectory(dir=self.cache, prefix='planar-')
        try:
            path=Path(directory.name)/'input.nc'
            with path.open('wb') as out:
                while size:
                    block=stream.read(min(size,1024**2))
                    if not block:raise ValueError('文件接收不完整')
                    out.write(block)
                    size-=len(block)
            field=Planar(path)
            field.directory=directory
            name='planar-'+secrets.token_hex(10)
            self.flow.planar[name]=field
            self.add_field(name,field,title[:96] or '二维 NetCDF')
            return dict(flow=name,frames=[self.records[f'{name}:{i}'] for i in range(len(field.times))])
        except Exception:
            directory.cleanup()
            raise

    def resolve(self,v):
        return (self.base/Path(v).expanduser()).resolve()

    def path(self,k,default=None):
        value=self.config.get(k,default)
        return self.resolve(value) if value else None

    def paths(self,k):
        return [self.resolve(v) for v in self.config.get(k,[])]

    def supports(self,capability):
        if capability=='fmt':
            fmt=self.path('fmt_root')
            return bool(fmt and self.dataset and (fmt/'experiments/Task6_FieldStore.py').is_file())
        return False

    def record(self,key):
        return self.records[key]

    def find_ivd(self,f):
        expected=self.hashes.get(f.get('folder','')+'/ivd.npy')
        if self.dataset and not expected:
            return None
        for root in self.ivd_roots:
            for digits in (3,4):
                path=root/f['flow']/f"frame_{f['index']:0{digits}d}"/'ivd.npy'
                if path.is_file():
                    st=path.stat()
                    if expected is None or digest(path,st.st_size,st.st_mtime_ns)==expected:
                        return path
        if expected and len(expected)==64 and all(c in '0123456789abcdef' for c in expected):
            saved=self.derived/(expected+'.npy')
            if saved.is_file():
                st=saved.stat()
                if digest(saved,st.st_size,st.st_mtime_ns)==expected:
                    return saved
        return None

    def preview_grid(self,f):
        if f.get('dimension')==2:raise ValueError('二维场请使用 LIC')
        grid=self.find_ivd(f)
        if grid:
            return grid,f,True,grid.parent==self.derived
        if not self.config.get('derive_ivd',True):
            raise ValueError('本帧缺少已校验 IVD，请配置 ivd_roots 或启用 derive_ivd')
        from .deviation import deviation
        field,i=self.flow.velocity(f['key'])
        with self.ivd_lock:
            grid=self.find_ivd(f)
            if grid:
                return grid,f,True,grid.parent==self.derived
            source=field.series[i] if field.series else field.path
            st=source.stat()
            signature=(str(source),st.st_mtime_ns,st.st_size,i,'raw-ivd-1')
            name=hashlib.sha256(repr(signature).encode()).hexdigest()
            volatile=self.derived/('preview-'+name+'.npy')
            expected=self.hashes.get(f.get('folder','')+'/ivd.npy')
            if not volatile.exists():
                data=deviation(field,i)
                self.derived.mkdir(parents=True,exist_ok=True)
                with tempfile.TemporaryDirectory(dir=self.derived) as tmp:
                    path=Path(tmp)/'ivd.npy'
                    np.save(path,data)
                    st=path.stat()
                    actual=digest(path,st.st_size,st.st_mtime_ns)
                    if expected==actual and tuple(f['shape_xyz'])==tuple(field.shape):
                        target=self.derived/(actual+'.npy')
                        path.replace(target)
                        return target,f,True,True
                    path.replace(volatile)
            # Native-resolution preview is never a candidate for FMT draft writes.
            view=dict(f,shape_xyz=list(field.shape),bounds_xyz=field.bounds.tolist())
            return volatile,view,False,True

    def manifest(self):
        frames=list(self.records.values())
        return dict(app='RapidFlowVis',api=1,frames=frames,dataset=self.version,
                    flows={r['flow']:r['name'] for r in frames},editor_token=self.token,
                    defaults=self.config.get('default_plugins',['coreline'] if self.supports('fmt') else []),
                    labelsPackage=bool(self.dataset),relative=bool(self.flow.observed),
                    defaultObserver=self.plugins.default_observer,plugins=self.plugins.list(),errors=self.plugins.errors)
