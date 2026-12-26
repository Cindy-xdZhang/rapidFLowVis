import os
import unittest
from unittest.mock import patch
import tempfile
import json
import struct
from pathlib import Path
import numpy as np
from netCDF4 import Dataset

os.environ.setdefault('NUMBA_CACHE_DIR', str(Path('tmp/coreline_demo/numba').resolve()))
import coreline_flow
from coreline_flow import Field, SnapshotCache, ACCELERATE
from coreline_integrate import integrate
from coreline_wire import pack_surface, pack_curves, pack_vectors, read_xyz


def unpack(data):
    n=4+struct.unpack_from('<I',data)[0]
    assert n%8==0
    return json.loads(data[4:n]),data[n:]


class Example(Field):
    def __init__(self):
        self.bounds=np.array([[-2.,2.]]*3)
        self.spacing=np.array([.125,.25,.5])
        self.times=np.array([0.,.125,.4,1.])
        z,y,x=np.mgrid[-2:2:9j,-2:2:17j,-2:2:33j]
        self.frames=[tuple(np.asarray(a,np.float32) for a in
                           (-y+.3*t,x+.4*t,z*.1+.25)) for t in self.times]

    def snapshot(self,i):
        return self.frames[i]


class TestAcceleration(unittest.TestCase):
    @unittest.skipUnless(ACCELERATE,'Numba disabled')
    def test_accuracy(self):
        f=Example()
        pts=np.array([[.3,.5,-.1],[.01,-.01,.5],[2.,2.,2.],[-2.,1.,.5]])
        for method in ('rk4','rk5','rk45'):
            for mode in ('stream','path'):
                for direction in ('forward','backward','both'):
                    args=(f,1,pts,mode,direction,.53,2,method,.19)
                    f.accelerated=False
                    ref=integrate(*args)
                    f.accelerated=True
                    actual=integrate(*args)
                    self.assertEqual(ref['clipped'],actual['clipped'])
                    self.assertEqual(ref['rejected'],actual['rejected'])
                    for a,b in zip(ref['lines'],actual['lines']):
                        np.testing.assert_allclose(a,b,rtol=1e-9,atol=1e-10)

    @unittest.skipUnless(ACCELERATE,'Numba disabled')
    def test_parallel_sampling_and_steps(self):
        f=Example()
        p=np.random.default_rng(22).uniform(-2.,2.,(400,3))
        slow=f.sample(1,p)
        f.accelerated=True
        np.testing.assert_allclose(f.sample(1,p),slow,atol=1.e-12)
        result=integrate(f,1,p[:96],'stream','both',.7,1,'rk45',.00001,arrays=True)
        self.assertTrue(result['clipped'])
        self.assertTrue(all(len(line)<=2401 for line in result['lines']))

    def test_lru(self):
        class Source:
            def _read_snapshot(self,i):
                return (np.full(16,i,'f4'),)
        field=Source()
        cache=SnapshotCache(128)
        first=cache.get(field,0)
        cache.get(field,1)
        self.assertIs(cache.get(field,0),first)
        cache.get(field,2)
        self.assertEqual(cache.bytes,128)
        self.assertNotIn((field,1),cache.entries)
        self.assertEqual(first[0][0],0)

    def test_read_only_netcdf(self):
        coreline_flow.prepare_mapping()
        with tempfile.TemporaryDirectory() as tmp:
            for kind in ('flat','chunked','scaled'):
                file=Path(tmp)/(kind+'.nc')
                with Dataset(file, 'w') as ds:
                    for name,n in zip('tzyx',[3,4,5,6]):
                        ds.createDimension(name,n)
                        ds.createVariable(name,'f8',(name,))[:]=np.arange(n)
                    for k,name in enumerate('uvw'):
                        v=ds.createVariable(name,'f4',tuple('tzyx'),compression='zlib' if kind=='chunked' else None)
                        if kind=='scaled': v.scale_factor=.5
                        v[:]=np.arange(360).reshape(3,4,5,6)+k
                with patch('coreline_flow.contiguous_layout',side_effect=AssertionError('layout queried at open')):
                    f=Field(file)
                # While HDF5 support loads, first access must work without waiting.
                with patch('coreline_flow._h5',None):
                    first=f._read_snapshot(0)
                    self.assertNotIsInstance(first[0],np.memmap)
                    self.assertEqual(first[0][0,0,0],0.)
                grid=f._read_snapshot(2)
                if kind!='flat':
                    self.assertIsNone(f.layout)
                elif coreline_flow._h5 and ACCELERATE:
                    self.assertIsInstance(grid[0],np.memmap)
                    self.assertFalse(grid[0].flags.writeable)
                with Dataset(file) as ds:
                    for v,k in zip(grid,'uvw'):
                        np.testing.assert_array_equal(v,ds[k][2])
                del grid,v

    def test_packets(self):
        points=np.arange(21,dtype=float).reshape(7,3)
        meta,buf=unpack(pack_surface(dict(surface=dict(points=points,faces=np.array([[0,1,2],[2,3,4]])))))
        self.assertEqual(meta['triangles'],2)
        np.testing.assert_array_equal(np.frombuffer(buf,'<f8',count=21).reshape(3,-1).T,points)
        np.testing.assert_array_equal(read_xyz(buf[:21*8]),points)
        with self.assertRaises(ValueError):
            read_xyz(buf[:21*8-1])
        np.testing.assert_array_equal(np.frombuffer(buf,'<u4',offset=168),[0,2,1,3,2,4])
        np.testing.assert_array_equal(np.frombuffer(unpack(pack_vectors(dict(vectors=points)))[1],'<f8'),points.ravel())
        for count in (1,2,3):
            meta,buf=unpack(pack_curves(dict(lines=[points.reshape(3,7)]*count)))
            offsets=np.frombuffer(buf,'<u4',count=count+1)
            np.testing.assert_array_equal(offsets,np.arange(count+1)*3)
            self.assertEqual(len(buf),8*((count+2)//2)+count*168)


if __name__=='__main__':
    unittest.main()
