"""Regression tests for the workbench without an external FMT installation."""
from contextlib import contextmanager
from http.client import HTTPConnection
from urllib.parse import quote
import hashlib
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest

import numpy as np

from rapidflowvis.deviation import deviation
from rapidflowvis.fields import Host
from rapidflowvis.server import create_server

ROOT = Path(__file__).resolve().parent


@contextmanager
def connected(host):
    with create_server(host, 0) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        client = HTTPConnection('127.0.0.1', server.server_port, timeout=15)
        try:
            yield client
        finally:
            client.close()
            server.shutdown()
            thread.join()


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.host = Host(self.base, {'plugin_dirs': [ROOT/'examples/plugins']})
        self.frame = self.host.records['vortex:0']
        self.query = dict(key='vortex:0',point=[0,0,0],normal=[0,0,1],params={'source':'raw'})

    def test_optional_editor(self):
        config = self.host.manifest()
        self.assertEqual(config['app'],'RapidFlowVis')
        self.assertEqual(config['defaults'],[])
        self.assertFalse(config['errors'])
        self.assertEqual(len(config['plugins']),len({p['id'] for p in config['plugins']}))
        self.assertIsNone(self.host.plugins.packages['coreline'].instance)
        with self.assertRaisesRegex(ValueError,'FMT'):
            self.host.plugins.call('coreline','frame',self.query)
        self.assertIsNone(self.host.plugins.packages['coreline'].instance)
        self.assertFalse((self.host.cache/'annotations').exists())

    def test_api_and_external_package(self):
        host = self.host
        host.flow.demo.accelerated = False
        with connected(host) as client:
            def request(path, body=None, **extra):
                client.request('GET' if body is None else 'POST',path,
                               body=None if body is None else json.dumps(body),headers=extra)
                response = client.getresponse()
                return response.status, response.read()
            code,page = request('/')
            self.assertEqual(code,200)
            self.assertIn(b'id="flowTools"',page)
            self.assertNotIn(b'id="annotations"',page)
            self.assertEqual(request('/plugins/coreline/panel.html')[0],200)
            self.assertNotEqual(request('/plugins/coreline/backend.py')[0],200)
            self.assertNotEqual(request('/plugins/coreline/../backend.py')[0],200)
            self.assertEqual(request('/api/manifest',Host='external.invalid')[0],403)
            path='/api/plugins/velocity-probe/run'
            body={'key':'vortex:0','params':{'axis':'x','samples':17}}
            auth={'X-Task6-Editor-Token':host.token}
            self.assertEqual(request(path,body)[0],403)
            self.assertEqual(request(path,body,Origin='https://external.invalid',**auth)[0],403)
            code,result=request(path,body,**auth)
            self.assertEqual(code,200,result)
            data=json.loads(result)
            self.assertEqual(len(data['points']),17)
            self.assertGreater(data['stats']['平均速度大小'],0)
            self.assertEqual(request('/api/plugins/velocity-probe/edit',body,**auth)[0],400)
            self.assertFalse((host.cache/'annotations').exists())

    def test_builtin_glyph_sampling_without_observer(self):
        host=self.host
        host.flow.observed=None
        host.flow.demo.accelerated=host.flow.drift.accelerated=False
        self.assertFalse(host.manifest()['relative'])
        points=[[0.,0.,0.],[.1,.2,0.]]
        with connected(host) as client:
            client.request('GET','/')
            page=client.getresponse().read()
            self.assertIn(b'id="showGlyphs"',page)
            self.assertIn(b'src="/glyphs.js"',page)
            self.assertIn(b'src="/glyph-sampling.js"',page)
            for key in ('vortex:0','drift:2'):
                client.request('GET','/api/flow/grid?key='+key)
                grid = json.loads(client.getresponse().read())
                raw,i=host.flow.velocity(key)
                self.assertEqual(grid['shape'],list(raw.shape))
                self.assertEqual(grid['bounds'],raw.bounds.tolist())
                client.request('POST','/api/flow/sample',json.dumps(dict(key=key,source='raw',points=points)),
                               headers={'X-Task6-Editor-Token':host.token})
                response=client.getresponse()
                self.assertEqual(response.status,200)
                vectors=json.loads(response.read())['vectors']
                np.testing.assert_allclose(vectors,raw.sample(i,np.array(points)),atol=1.e-8)
        self.assertFalse((host.cache/'observed').exists())
        self.assertFalse((host.cache/'annotations').exists())

    def test_packed_sampling_uses_explicit_field_without_cross_talk(self):
        host = self.host
        host.flow.drift.accelerated = False
        xyz = np.array([[.1,.2,.3],[-.5,.7,.1],[.44,-.21,-.19]],dtype='<f8')
        options = {'id':'mls-ivd','options':{'radius':2,'samples':33}}
        with connected(host) as client:
            def sample(field,code=200):
                headers = {'X-Task6-Editor-Token':host.token,'Content-Type':'application/x-coreline-xyz',
                           'X-Coreline-Frame':quote('drift:2')}
                if field is not None:
                    headers['X-RapidFlow-Field'] = quote(json.dumps(field))
                client.request('POST','/api/flow/sample',xyz.T.tobytes(),headers)
                response = client.getresponse()
                result = json.loads(response.read())
                self.assertEqual(response.status,code,result)
                if code==200:
                    return np.array(result['vectors'])
            raw = sample(None)
            u = sample(dict(source='observer',observer=options))
            w = sample(dict(source='relative',observer=options))
            other = sample(dict(source='observer',observer={'id':'mls-ivd','options':{'radius':1}}))
            np.testing.assert_allclose(u+w,raw,atol=2.e-8)
            self.assertFalse(np.allclose(other,u))
            np.testing.assert_array_equal(sample(None),raw)
            np.testing.assert_array_equal(sample(dict(source='observer',observer=options)),u)
            sample(dict(source='relative',observer={'id':'unknown'}),400)
            sample(dict(key='drift:1'),400)
        self.assertFalse((host.cache/'observed').exists())
        self.assertFalse((host.cache/'annotations').exists())

    def test_derivation_and_provenance(self):
        host=self.host
        field=host.flow.demo
        field.series=None
        field.path=self.base/'source'
        field.path.write_bytes(b'vortex')
        raw=deviation(field,0)
        self.assertTrue(np.isfinite(raw).all())
        original=self.base/'target.npy'
        np.save(original,raw)
        self.frame['folder']='frames/vortex/frame_000'
        host.ivd_roots=[]
        host.dataset=self.base/'dataset'
        key=self.frame['folder']+'/ivd.npy'
        host.hashes[key]=hashlib.sha256(original.read_bytes()).hexdigest()
        path,_,verified,derived=host.preview_grid(self.frame)
        self.assertTrue(verified and derived)
        self.assertEqual(path,host.find_ivd(self.frame))
        host.hashes[key]='0'*64
        preview,_,verified,derived=host.preview_grid(self.frame)
        self.assertTrue(derived)
        self.assertFalse(verified)
        self.assertNotEqual(path,preview)
        self.assertIsNone(host.find_ivd(self.frame))

    def test_bad_query(self):
        for point,normal,params in [([40,0,0],[0,0,1],{}),([0,0,0],[0,0,0],{}),
                                    ([0,0,0],[0,0,1],{'count':32}),([0,0,0],[0,0,1],{'source':'relative'})]:
            with self.assertRaises(ValueError):
                self.host.plugins.call('pv-b-fd','run',dict(self.query,point=point,normal=normal,params=params))

    def test_python_operators(self):
        grid=self.host.flow.demo.grid
        before=[a.tobytes() for a in grid]
        for plugin in ('pv-b-fd','pv-b-cubic','pv-axis','pv-convective','pv-vorticity'):
            with self.subTest(plugin=plugin):
                result=self.host.plugins.call(plugin,'run',self.query)
                self.assertEqual(result['stats']['有效截面'],'9 / 9')
                self.assertGreater(result['stats']['速度梯度范数'],0)
                np.testing.assert_allclose(result['points'][4],[.031,-.043,0],atol=3.e-4)
                json.dumps(result,allow_nan=False)
        for model in ('pv-a','pv-a-low'):
            result=self.host.plugins.call(model,'run',dict(self.query,params={'steps':25}))
            self.assertEqual(result['stats']['拟合步数'],25)
            json.dumps(result,allow_nan=False)
        self.assertEqual(before,[a.tobytes() for a in grid])
        self.assertIsNone(self.host.plugins.packages['coreline'].instance)
        self.assertFalse((self.host.cache/'annotations').exists())

    def test_reference_and_discovery(self):
        from pv_compare.dpv_lab.operators import library
        from pv_compare.bezier.native import library as reference
        try:
            library()
            reference()
        except OSError as e:
            self.skipTest(str(e))
        baseline=self.host.plugins.call('bezier','run',self.query)
        self.assertGreater(len(baseline['segments']),0)
        for method in ('guarded','interval','triangle','lift','raw-triangle'):
            result=self.host.plugins.call('pv-'+method,'run',self.query)
            json.dumps(result,allow_nan=False)
            self.assertEqual(len(result['points']),9)
            if method!='raw-triangle':
                np.testing.assert_allclose(result['points'],baseline['points'],atol=1.e-6)
        self.assertFalse((self.host.cache/'annotations').exists())


if __name__=='__main__':
    unittest.main()
