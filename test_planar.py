import io
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from netCDF4 import Dataset

from rapidflowvis.fields import Host
from rapidflowvis.planar import Planar, DoubleGyre, slice_vectors
from coreline_wire import MIME
from test_rapidflowvis import connected


class PlanarTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.path=self.root/'unsteady.nc'
        with Dataset(self.path,'w') as d:
            for key,values in [('x',[2.,1.,0.]),('y',[-1.,1.]),('time',[0.,.25,1.])]:
                d.createDimension(key,len(values))
                d.createVariable(key,'f8',(key,))[:]=values
            x,t,y=np.meshgrid(d['x'][:],d['time'][:],d['y'][:],indexing='ij')
            d.createVariable('u','f8',('x','time','y'))[:]=x+t
            d.createVariable('v','f8',('x','time','y'))[:]=y

    def test_netcdf_axis_order_and_time(self):
        field=Planar(self.path)
        self.assertEqual(field.shape,(3,2,1))
        self.assertEqual(field.times.tolist(),[0,.25,1.])
        np.testing.assert_allclose(field.sample(1,np.array([[.75,-.5,0.]])),[[1.,-.5,0.]])
        host=Host(self.root,dict(flows2d={'a':'unsteady.nc'}))
        self.assertEqual(host.record('a:1')['dimension'],2)
        opts=dict(key='a:1',mode='path',direction='both',length=.15,intervals=1,points=[[1.,.25,0.]])
        line=np.array(host.flow.run('integrate',opts)['lines'][0])
        self.assertGreater(len(line),3)
        self.assertLess(line[0,6],.25)
        self.assertGreater(line[-1,6],.25)
        self.assertTrue((line[:,2]==0.).all())
        cloud=host.flow.run('domain',dict(opts,count=400,batch=0,offset=0))
        self.assertTrue(all(row[2]==0. for line in cloud['lines'] for row in line))

    def test_projection_and_mask(self):
        a=1/np.sqrt(2.)
        p=dict(origin=[0.,-1.,0.],u=[a,a,0],v=[-a,a,0],size=[2.,1.],resolution=32)
        meta,pixels=slice_vectors(Planar(self.path),1,p)
        self.assertEqual((meta['width'],meta['height']),(32,16))
        self.assertTrue(np.any(pixels[:,3]==0.))
        np.testing.assert_allclose(pixels[0,:2]*meta['peak'],[-.75*a,-1.25*a],atol=1e-6)
        for bad in [dict(u=p['v']),dict(resolution=900),dict(size=[1,0]),dict(origin=[0,0,np.nan])]:
            with self.assertRaises(ValueError):
                slice_vectors(DoubleGyre(),0,dict(p,**bad))

    def test_oblique_section_removes_normal_velocity(self):
        # Local v = (0, .8, .6). Vary the in-plane velocity in world space,
        # and add a large normal component which must not affect the texture.
        class Volume:
            bounds = np.array([[0.,1.]]*3)
            def inside(self, xyz):
                return ((xyz>=0)&(xyz<=1)).all(axis=1)

            def sample_sparse(self, i, xyz):
                x,y,z=xyz.T
                speed=y+2*z
                v=np.column_stack((x,.8*speed-6,.6*speed+8))
                v[-1]=np.nan
                return v

        args=dict(origin=[0,0,0],u=[1,0,0],v=[0,.8,.6],size=[1,1],resolution=16)
        meta,pixels=slice_vectors(Volume(),0,args)
        p=pixels.reshape(16,16,4)
        np.testing.assert_allclose(p[0,0],[0,0,0,1],atol=1e-6)
        np.testing.assert_array_equal(p[-1,-1],[0,0,0,0])
        np.testing.assert_allclose(p[9,6,:3]*meta['peak'],[.4,1.2,np.hypot(.4,1.2)],rtol=1e-6)
        self.assertAlmostEqual(meta['peak'],np.hypot(14/15,2),places=6)

    def test_local_import_and_binary_slice(self):
        host=Host(self.root,{})
        auth={'X-Task6-Editor-Token':host.token,'Content-Type':'application/x-netcdf'}
        with connected(host) as client:
            client.request('POST','/api/flow/import2d',self.path.read_bytes())
            r=client.getresponse()
            self.assertEqual(r.status,403)
            r.read()
            client.request('POST','/api/flow/import2d',self.path.read_bytes(),auth)
            r=client.getresponse()
            self.assertEqual(r.status,200)
            info=json.loads(r.read())
            self.assertEqual(len(info['frames']),3)
            name=info['flow']
            self.addCleanup(host.flow.planar[name].directory.cleanup)
            body=dict(key=name+':0',origin=[0,-1,0],u=[1,0,0],v=[0,1,0],size=[2,2],resolution=20)
            client.request('POST','/api/flow/plane',json.dumps(body),dict(auth,Accept=MIME))
            r=client.getresponse()
            self.assertEqual(r.status,200)
            packet=r.read()
            n=int.from_bytes(packet[:4],'little')
            self.assertEqual(json.loads(packet[4:4+n])['layout'],'plane')
            self.assertEqual(len(packet[4+n:]),20*20*4*4)
        with self.assertRaises((ValueError,OSError)):
            host.import_planar(io.BytesIO(b'bad'),3,'invalid')
        self.assertFalse((host.cache/'annotations').exists())


if __name__=='__main__':
    unittest.main()
