"""Analytic and end-to-end GGT17 checks. No FMT package is required."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from netCDF4 import Dataset
import numpy as np

from coreline_flow import SnapshotCache
from coreline_observer import Pending
from rapidflowvis.fields import Host
from rapidflowvis.plugins.ggt17.solver import LIB, Solver, inputs, stencil
from test_rapidflowvis import connected


DRIFT = np.array([.25,-.125,.0625])


def write_field(path, times):
    # Quadratics make centered x, y, z and t differences exact away from the
    # boundary. Three dissimilar components avoid a symmetry of the observer.
    with Dataset(path,'w',format='NETCDF3_CLASSIC') as ds:
        axis = np.linspace(-1.,1.,13)
        for name,coords in (('x',axis),('y',axis),('z',axis),('t',times)):
            ds.createDimension(name,len(coords))
            ds.createVariable(name,'f8',(name,))[:] = coords
        vars = [ds.createVariable(k,'f4',('t','z','y','x')) for k in 'uvw']
        z,y,x = np.meshgrid(axis,axis,axis,indexing='ij')
        for i,t in enumerate(times):
            a,b,c = [p-s*t for p,s in zip((x,y,z),DRIFT)]
            fields = (1+.2*a*a-b+.75*b*c, .3+c*c+a+.5*a*b, -.6+.5*b*b+c-.5*a*c)
            for out,v,s in zip(vars,fields,DRIFT):
                out[i] = v+s


def wait(fn):
    limit = time.monotonic()+20
    while True:
        try:
            return fn()
        except Pending:
            if time.monotonic()>limit:
                raise
            time.sleep(.01)


class GGT17Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # Avoid retaining temporary file mappings in the process-wide cache.
        self.enterContext(patch('coreline_flow.SNAPSHOTS',SnapshotCache(0)))
        self.base = Path(tmp.name)
        self.path = self.base/'velocity.nc'
        write_field(self.path,[-.4,-.2,0,.2,.4])
        self.config = dict(raw_files={'travelling':self.path},ggt17_engine='numpy',compute_threads=2)
        self.host = Host(self.base,self.config)
        self.raw,_ = self.host.flow.velocity('travelling:2')
        self.raw.accelerated = False

    def request(self,action='run',**extra):
        return self.host.plugins.call('ggt17',action,{'key':'travelling:2','observerRadius':3,**extra})

    def solve(self,raw,i):
        progress = []
        result,_ = Solver(self.host).run(raw,i,3,progress.append)
        self.assertEqual(progress,list(range(1,14)))
        return result

    def test_translating_texture(self):
        w = self.solve(self.raw,2)
        v = np.stack(self.raw.snapshot(2),axis=-1)
        u = (v-w)[4:-4,4:-4,4:-4]
        np.testing.assert_allclose(u,np.broadcast_to(DRIFT,u.shape),atol=3e-5)

    @unittest.skipUnless(LIB.is_file(),'optional native build')
    def test_native_matches_analytic_and_portable(self):
        portable = self.solve(self.raw,2)
        self.host.config['ggt17_engine']='native'
        native = self.solve(self.raw,2)
        np.testing.assert_allclose(native[4:-4,4:-4,4:-4],portable[4:-4,4:-4,4:-4],atol=3e-5)
        for i in (0,4):
            self.assertTrue(np.isfinite(self.solve(self.raw,i)).all())

    def test_rotating_observer_and_independent_derivatives(self):
        # Prescribe the instantaneous invariance equation, including nonzero
        # angular and translational derivatives. Fit u at non-central points.
        z,y,x = np.mgrid[-1:1:13j,-1:1:13j,-1:1:13j]
        pos = np.stack([x,y,z],axis=-1)
        omega = np.array([.21,-.09,.3])
        u = np.cross(omega,pos)+DRIFT
        ut = np.cross([-.17,.11,.07],pos)+[.19,.04,-.21]
        raw = self.raw
        velocity = np.stack(raw.snapshot(2),axis=-1).astype(float)
        jacobian = np.stack(np.gradient(velocity,1/6,axis=(2,1,0)),axis=-1)
        vt = np.cross(omega,velocity)-(jacobian@u[...,None])[...,0]+ut
        def sample(i):
            return tuple(np.moveaxis(velocity+raw.times[i]*vt,-1,0))
        with patch.object(raw,'snapshot',sample):
            for engine in (['numpy','native'] if LIB.is_file() else ['numpy']):
                self.host.config['ggt17_engine']=engine
                solved = velocity-self.solve(raw,2)
                np.testing.assert_allclose(solved[4:-4,4:-4,4:-4],u[4:-4,4:-4,4:-4],atol=3e-5)

    def test_irregular_time_and_endpoints(self):
        write_field(self.path,[-.51,-.25,0,.2,.3])
        host = Host(self.base,self.config)
        raw,_ = host.flow.velocity('travelling:2')
        self.assertEqual(stencil(raw.times,2),((1,2,3),'nonuniform'))
        u = np.stack(raw.snapshot(2),axis=-1)-self.solve(raw,2)
        np.testing.assert_allclose(u[6,6,6],DRIFT,atol=3e-5)
        for i,j,mode in [(0,1,'forward'),(4,3,'backward')]:
            self.assertEqual(stencil(raw.times,i),((i,j),mode))
            data,_,dt = inputs(raw,i)
            self.assertEqual(dt,0.)
            np.testing.assert_allclose(data[0,...,1],(raw.snapshot(j)[1]-raw.snapshot(i)[1])/(raw.times[j]-raw.times[i]),atol=1e-6)
            self.assertTrue(np.isfinite(self.solve(raw,i)).all())
        with self.assertRaises(ValueError):
            stencil([0],0)

    def test_lazy_generation_and_cache(self):
        original = hashlib.sha256(self.path.read_bytes()).digest()
        self.assertTrue(self.host.manifest()['relative'])
        self.assertEqual(self.request('status')['origin'],'missing')
        with self.assertRaises(Pending):
            self.request('prepare')
        s = wait(self.request)
        self.assertEqual(s['origin'],'cache')
        self.assertEqual(s['inputs'],[1,2,3])
        self.assertFalse({'vectors','points','spacing'} & s.keys())
        np.testing.assert_allclose(s['probe']['u'],DRIFT,atol=3e-5)
        np.testing.assert_allclose(np.add(s['probe']['u'],s['probe']['relative']),s['probe']['v'])
        self.assertEqual(self.request('status',observerRadius=5)['origin'],'missing')
        new = Host(self.base,self.config)
        body = dict(key='travelling:2',observerRadius=3)
        self.assertTrue(new.plugins.call('ggt17','status',body)['ready'])
        metadata = next(new.cache.rglob('generation.json'))
        metadata.write_text('{broken',encoding='utf8')
        self.assertFalse(new.plugins.call('ggt17','status',body)['ready'])
        self.assertTrue(wait(lambda:new.plugins.call('ggt17','prepare',body))['ready'])
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).digest(),original)
        self.assertFalse((self.host.cache/'annotations').exists())

    def test_manifest_checks_and_stale_legacy(self):
        host = self.host
        row = host.records['travelling:2']
        # Sparse label frame 17 is physical raw snapshot 2.
        row.update(index=17,folder='frames/travelling/frame_017')
        host.dataset = self.base/'archive'
        host.field_roots=[host.dataset/'frames']
        path = host.dataset/row['folder']/'relative_velocity.npy'
        path.parent.mkdir(parents=True)
        np.save(path,np.ones((13,13,13,3),dtype='f4'))
        expected = hashlib.sha256(path.read_bytes()).hexdigest()
        host.hashes[row['folder']+'/relative_velocity.npy']=expected
        r = self.request('status',observerRadius=11)
        self.assertEqual(r['origin'],'archive')
        self.assertTrue(r['verified'])
        self.assertEqual(self.request('inventory')['results'],[{'radius':11,'origin':'archive'}])
        self.assertEqual(r['inputs'],[1,2,3])
        self.assertFalse(self.request('status',observerRadius=3)['ready'])
        path.write_bytes(b'broken')
        old = host.flow.observed.cache/'travelling/frame_002'
        old.mkdir(parents=True)
        (old/'generation.json').write_text('not-json',encoding='utf-8')
        r = wait(lambda:self.request('prepare',observerRadius=11))
        self.assertEqual(r['origin'],'cache')
        self.assertFalse(r['verified'])
        self.assertEqual(path.read_bytes(),b'broken')
        self.assertEqual((old/'generation.json').read_text(encoding='utf-8'),'not-json')

    def test_sparse_samples_use_only_selected_field(self):
        points = [[0.,0.,0.],[.12,-.22,.08],[-.31,.27,.14]]
        query = dict(key='travelling:2',points=points,observerRadius=3)
        def sample(source):
            return self.host.flow.run('sample',dict(query,source=source),arrays=True)['vectors']
        v = sample('raw')
        self.assertFalse(self.request('status')['ready'])
        field,i = self.host.flow.velocity(query['key'],'observer',observer_radius=3)
        with patch.object(field,'snapshot',side_effect=AssertionError('allocated a full observer grid')):
            u = wait(lambda:sample('observer'))
        w = sample('relative')
        np.testing.assert_allclose(u+w,v,atol=1.e-12)
        self.assertEqual(self.request('status',observerRadius=11)['origin'],'missing')
        # Point probes and the full-volume consumer agree to float32 precision.
        np.testing.assert_allclose(u,field.sample(i,np.array(points)),atol=2.e-7)

    def test_consumer_integration(self):
        body = dict(key='travelling:2',points=[[0,0,0]],source='relative',
                    mode='path',length=1.,intervals=1,direction='both',observerRadius=3)
        result = wait(lambda:self.host.flow.run('integrate',body))
        self.assertGreater(len(result['lines'][0]),2)
        for i in (1,2,3):
            self.assertTrue(self.request('status',key=f'travelling:{i}')['ready'])
        self.assertFalse(self.request('status',key='travelling:0')['ready'])
        u = self.host.flow.run('sample',dict(body,source='observer'))['vectors'][0]
        np.testing.assert_allclose(u,DRIFT,atol=3e-5)
        field,i = self.host.flow.velocity('travelling:2','observer',observer_radius=3)
        self.assertFalse(field.snapshot(i)[0].flags.writeable)
        domain = self.host.flow.run('domain',dict(body,count=400,batch=0,offset=0,mode='stream',length=.01))
        self.assertEqual(len(domain['lines']),400)

    def test_http_download(self):
        with connected(self.host) as client:
            headers={'X-Task6-Editor-Token':self.host.token,'Content-Type':'application/json'}
            def download(source):
                client.request('POST','/api/plugins/ggt17/export',
                               json.dumps(dict(key='travelling:2',observerRadius=3,source=source)),headers)
                res = client.getresponse()
                data = res.read()
                if res.status==202:
                    raise Pending(json.loads(data)['pending'])
                self.assertEqual(res.status,200)
                self.assertEqual(res.getheader('Content-Type'),'application/x-npy')
                return np.load(io.BytesIO(data))
            u=wait(lambda:download('observer'))
            w=download('relative')
        self.assertEqual(w.shape,(13,13,13,3))
        self.assertEqual(w.dtype,np.float32)
        np.testing.assert_allclose(u+w,np.stack(self.raw.snapshot(2),axis=-1),atol=3e-7)

    def test_reject_invalid_requests(self):
        for extra in (dict(observerRadius=0),dict(observerRadius=1.5),dict(observerRadius=33)):
            with self.assertRaises(ValueError):
                self.request('status',**extra)
        demo = Host(self.base,{})
        self.assertFalse(demo.plugins.call('ggt17','status',dict(key='vortex:0'))['available'])
        with self.assertRaises(ValueError):
            demo.plugins.call('ggt17','run',dict(key='vortex:0'))


if __name__=='__main__':
    unittest.main()
