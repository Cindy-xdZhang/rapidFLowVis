"""Analytic MLS tests independent of FMT and the optional native library."""
from dataclasses import asdict,replace
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from coreline_flow import SnapshotCache, region_reader
from coreline_observer import Pending
from rapidflowvis.fields import Host
from rapidflowvis.plugins.mls_ivd.solver import LIB, Settings, Solver, offsets, parse, weights
from test_ggt17 import DRIFT, wait, write_field
from test_rapidflowvis import connected


class MLSChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch('coreline_flow.SNAPSHOTS',SnapshotCache(0)))
        self.base = Path(tmp.name)
        self.path = self.base/'flow.nc'
        write_field(self.path,[-.4,-.2,0,.2,.4])
        self.host = Host(self.base,dict(raw_files={'travel':self.path},mls_engine='numpy',compute_threads=2))
        self.key = 'travel:2'
        self.raw,_ = self.host.flow.velocity(self.key)
        self.raw.accelerated = False
        self.pkg = self.host.plugins.owners['mls-ivd']
        self.solver = self.pkg.load().solver
        self.options = dict(radius=2,samples=33,seed=37,ridge=.003)
        self.observer = dict(id='mls-ivd',options=self.options)

    def call(self,op,**extra):
        return self.pkg.call('mls-ivd',op,dict(key=self.key,options=self.options)|extra)

    def test_registered_independently_and_lazy(self):
        self.assertEqual(self.host.plugins.errors,[])
        self.assertEqual(self.host.manifest()['defaultObserver'],'ggt17')
        self.assertIs(self.host.flow.observed,self.host.plugins.owners['ggt17'].load())
        self.assertEqual(asdict(Settings()),self.pkg.descriptors['mls-ivd']['observerDefaults'])
        self.assertIsNone(self.solver.latest)
        status = self.call('status')
        self.assertEqual(status['inputs'],[1,2,3])
        self.assertFalse(status['ready'])
        self.assertIsNone(self.solver.latest)
        self.assertFalse((self.host.cache/'observed').exists())

    def test_nested_sampling(self):
        s = parse(self.options)
        a,b,c = (offsets(replace(s,samples=n)) for n in [33,65,0])
        np.testing.assert_array_equal(a,b[:33])
        np.testing.assert_array_equal(b,c[:65])
        np.testing.assert_array_equal(c[1::2],-c[2::2])
        self.assertEqual(len(np.unique(c,axis=0)),s.population)
        np.testing.assert_array_equal(c[0],[0,0,0])
        self.assertFalse(np.array_equal(a,offsets(replace(s,seed=18))))

    def test_ridge_between_equal_endpoints_and_physical_metric(self):
        frame = self.solver.frame(self.raw,2)
        frame.guide.fill(0.)
        frame.spacing = np.array([1.,2.,3.])
        s = Settings(normalize=False,weight=.1)
        xyz = np.array([[4,6,6]])
        d = np.array([[0,0,0],[4,0,0],[0,2,0],[0,0,-1],[-5,0,0]])
        _,_,_,length,w = weights(frame,s,xyz,d)
        np.testing.assert_allclose(length,[0,4,4,3])
        np.testing.assert_allclose(w,np.exp(-s.weight*length**2))
        frame.guide[:,:,6] = 5.
        guided = weights(frame,s,xyz,d)[-1]
        # Two constant stretches of length 1 and two slope-5 ramps.
        self.assertAlmostEqual(guided[1],np.exp(-.1*(2+2*np.sqrt(26))**2),places=12)
        self.assertLess(guided[1],w[1]*.001)
        np.testing.assert_allclose(guided[[0,2,3]],w[[0,2,3]])
        np.testing.assert_allclose(weights(frame,replace(s,gain=0),xyz,d)[-1],w)
        np.testing.assert_allclose(weights(frame,replace(s,weight=0),xyz,d)[-1],1.)

    def test_separates_two_opposing_motions(self):
        # Prescribe a guide ridge one cell to the right of the query.
        frame = self.solver.frame(self.raw,2)
        frame.guide.fill(0.)
        frame.guide[:,:,7] = 5.
        jac = np.stack(np.gradient(frame.v.astype(float),1/6,axis=(2,1,0)),axis=-1)
        translation = np.broadcast_to(DRIFT,frame.v.shape).copy()
        translation[:,:,7:] *= -1
        frame.vt[:] = -(jac@translation[...,None])[...,0]
        center = (6,6,6)
        ids = [np.ravel_multi_index(center,frame.guide.shape)]
        def estimate(gain):
            settings = Settings(ridge=0,normalize=False,gain=gain)
            return frame.v[center]-self.solver.solve(frame,settings,ids)[0]
        self.assertGreater(np.linalg.norm(estimate(0)-DRIFT),.1)
        np.testing.assert_allclose(estimate(1),DRIFT,atol=2.e-5)

    def test_translation_nonuniform_time_and_boundary_stencils(self):
        write_field(self.path,[-.51,-.25,0,.2,.3])
        raw,_ = Host(self.base,self.host.config).flow.velocity(self.key)
        data = self.solver.frame(raw,2)
        ids = np.ravel_multi_index(np.mgrid[4:9,4:9,4:9].reshape(3,-1),data.guide.shape)
        v = data.v.reshape(-1,3)[ids]
        for n in [0,65]:
            w = self.solver.solve(data,Settings(radius=2,samples=n,ridge=0),ids)
            np.testing.assert_allclose(v-w,np.broadcast_to(DRIFT,w.shape),atol=4.e-5)
        for i,j in [(0,1),(4,3)]:
            data = self.solver.frame(raw,i)
            np.testing.assert_allclose(data.vt[...,1],(raw.snapshot(j)[1]-data.v[...,1])/
                                       (raw.times[j]-raw.times[i]),atol=3.e-6)

    def test_angular_and_translational_derivatives(self):
        raw = self.raw
        z,y,x = np.mgrid[-1:1:13j,-1:1:13j,-1:1:13j]
        pos = np.stack([x,y,z],axis=-1)
        velocity = np.stack(raw.snapshot(2),axis=-1).astype(float)
        omega = np.array([.21,-.09,.3])
        u = np.cross(omega,pos)+DRIFT
        ut = np.cross([-.17,.11,.07],pos)+[.19,.04,-.21]
        jac = np.stack(np.gradient(velocity,1/6,axis=(2,1,0)),axis=-1)
        vt = np.cross(omega,velocity)-(jac@u[...,None])[...,0]+ut
        def sample(i):
            return tuple(np.moveaxis(velocity+raw.times[i]*vt,-1,0))
        with patch.object(raw,'snapshot',sample):
            frame = self.solver.frame(raw,2)
            ids = np.ravel_multi_index(np.mgrid[4:9,4:9,4:9].reshape(3,-1),frame.guide.shape)
            w = self.solver.solve(frame,Settings(radius=2,ridge=0),ids)
            np.testing.assert_allclose((velocity-u).reshape(-1,3)[ids],w,atol=2.e-5)

    @unittest.skipUnless(LIB.is_file(),'optional native build')
    def test_native_and_portable_including_edges(self):
        self.host.config['mls_engine']='native'
        native = Solver(self.host)
        frame = self.solver.frame(self.raw,2)
        # Make trilinear samples of the guide unambiguously nontrivial.
        frame.guide[:,:,4:6] += .81
        frame.bounds[:,1] = [1.,2.2,3.4]
        frame.spacing = np.ptp(frame.bounds,axis=1)/12
        ids = np.r_[0,1,12,13,168,169,2196, np.random.default_rng(15).integers(0,2197,90)]
        s = parse(self.options)
        for settings in [s,replace(s,gain=0),replace(s,samples=0),replace(s,weight=0),
                         replace(s,weight=.00625,normalize=False,ridge=10)]:
            w = self.solver.solve(frame,settings,ids)
            np.testing.assert_allclose(native.solve(frame,settings,ids),w,atol=1.e-6)
        volume = native.solve(frame,s)
        np.testing.assert_array_equal(volume.reshape(-1,3)[ids],native.solve(frame,s,ids))

    def test_underdetermined_motion(self):
        frame = self.solver.frame(self.raw,2)
        frame.v[:] = [.3,.2,-.1]
        frame.vt[:] = [.1,-.1,.8]
        frame.guide.fill(0)
        frame.spread = 0.
        ids = [0,1,819,915,1060,2196]
        s = Settings(radius=2,ridge=0)
        w = self.solver.solve(frame,s,ids)
        self.assertTrue(np.isfinite(w).all())
        if LIB.is_file():
            self.host.config['mls_engine']='native'
            native = Solver(self.host)
            np.testing.assert_allclose(native.solve(frame,s,ids),w,atol=2.e-6)

    def test_solve_probe_sparse_volume_and_cache_isolation(self):
        before = self.path.read_bytes()
        points = [[-.99,0,1],[1,-1,-1],[0,0,0],[.1,.23,-.41],[1,1,1]]
        body = dict(key=self.key,points=points,observer=self.observer)
        def sample(source):
            return np.array(self.host.flow.run('sample',dict(body,source=source))['vectors'])
        v,u,w = map(sample,['raw','observer','relative'])
        np.testing.assert_allclose(v,u+w,atol=2e-8)
        result = self.call('probe')
        self.assertEqual(result['used'],33)
        self.assertEqual(result['count'],125)
        self.assertGreater(result['effective'],1)
        np.testing.assert_allclose(w[2],result['relative'],atol=1e-8)
        self.assertAlmostEqual(np.linalg.norm(np.subtract(result['u'],result['fullU'])),result['delta'])
        self.assertFalse(self.call('status')['ready'])
        self.assertFalse((self.host.cache/'observed').exists())
        status = wait(lambda:self.call('run'))
        self.assertTrue(status['ready'])
        self.assertEqual(status['origin'],'cache')
        np.testing.assert_allclose(sample('relative'),w,atol=1e-7)
        np.testing.assert_allclose(sample('observer'),u,atol=1e-7)
        self.assertTrue(self.call('status')['ready'])
        for changed in [dict(weight=.5),dict(seed=22),dict(samples=0),dict(radius=1),dict(normalize=False)]:
            self.assertFalse(self.call('status',options=self.options|changed)['ready'])
        self.assertFalse(self.host.plugins.call('ggt17','status',dict(key=self.key,observerRadius=2))['ready'])
        self.assertEqual(self.path.read_bytes(),before)
        self.assertFalse((self.host.cache/'annotations').exists())

    def test_local_pv_blocks_match_dense_without_starting_volume(self):
        reads = []
        for source in ('relative','observer'):
            field,i = self.host.flow.velocity(self.key,source,observer=self.observer)
            shape,read = region_reader(field,i)
            np.testing.assert_array_equal(shape,[13]*3)
            lo,hi = np.array([1,4,0]),np.array([13,9,7])
            block = read(lo,hi)
            self.assertEqual(block.shape,(7,5,12,3))
            reads.append((field,block))
        self.assertFalse(self.call('status')['ready'])
        wait(lambda:self.call('prepare'))
        for field,block in reads:
            _,read = region_reader(field,2)
            np.testing.assert_allclose(read(lo,hi),block,atol=1.e-7)

    def test_consumer_integration_and_export(self):
        body = dict(key=self.key,points=[[0,0,0]],source='relative',observer=self.observer,
                    mode='path',length=.2,intervals=1,direction='both')
        out = wait(lambda:self.host.flow.run('integrate',body))
        self.assertGreater(len(out['lines'][0]),2)
        for i in (1,2,3):
            self.assertTrue(self.call('status',key=f'travel:{i}')['ready'])
        self.assertFalse(self.call('status',key='travel:0')['ready'])
        with connected(self.host) as client:
            def download(source):
                client.request('POST','/api/plugins/mls-ivd/export',
                    json.dumps(dict(key=self.key,options=self.options,source=source)),
                    {'X-Task6-Editor-Token':self.host.token,'Content-Type':'application/json'})
                res = client.getresponse()
                payload = res.read()
                if res.status==202:
                    raise Pending()
                self.assertEqual(res.status,200)
                self.assertEqual(res.getheader('Content-Type'),'application/x-npy')
                return np.load(io.BytesIO(payload))
            u,w = wait(lambda:download('observer')),download('relative')
        self.assertEqual(u.dtype,np.float32)
        np.testing.assert_allclose(u+w,np.stack(self.raw.snapshot(2),axis=-1),atol=4.e-7)

    def test_inventory_only_lists_compatible_snapshots(self):
        self.assertEqual(self.call('inventory')['results'],[])
        self.assertFalse((self.host.cache/'observed').exists())
        for seed in (19,41):
            wait(lambda:self.call('prepare',options=self.options|dict(seed=seed)))
        rows = self.call('inventory')['results']
        self.assertEqual(sorted(r['options']['seed'] for r in rows),[19,41])
        self.assertFalse(self.call('inventory',key='travel:1')['results'])
        self.assertTrue(all(set(r)=={'options','origin'} for r in rows))
        # Corrupt one file. Listing must skip the result, leaving it untouched.
        folder = self.pkg.load().cache/'mls-ivd'
        path = next(folder.rglob('relative_velocity.npy'))
        path.write_bytes(b'incomplete')
        self.assertEqual(len(self.call('inventory')['results']),1)
        self.assertEqual(path.read_bytes(),b'incomplete')

    def test_invalid_data(self):
        for bad in [dict(radius=0),dict(radius=True),dict(samples=999999),dict(weight=-1),
                    dict(gain=float('nan')),dict(seed=-1),dict(ridge='1'),dict(normalize=1),dict(path='x')]:
            with self.assertRaises(ValueError):
                self.call('status',options=bad)
        with self.assertRaises(ValueError):
            self.host.flow.velocity(self.key,'relative',observer=dict(id='missing'))
        with self.assertRaises(ValueError):
            self.call('probe',probe=[0.,0.,2.])
        demo = Host(self.base,{})
        self.assertFalse(demo.plugins.call('mls-ivd','status',dict(key='vortex:0'))['available'])
        with self.assertRaises(ValueError):
            demo.plugins.call('mls-ivd','run',dict(key='vortex:0'))


if __name__=='__main__':
    unittest.main()
