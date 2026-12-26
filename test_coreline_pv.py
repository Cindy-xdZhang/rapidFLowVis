import unittest
import numpy as np
from coreline_pv import trace


class Swirl:
    def __init__(self):
        self.spacing = np.array([.08, .1, .12])
        self.bounds = np.array([[-2,2],[-2,2],[-3,3]])
        self.z,self.y,self.x = np.meshgrid(np.linspace(-3,3,51), np.linspace(-2,2,41),
                                          np.linspace(-2,2,51), indexing='ij')

    def snapshot(self, i):
        return (-self.y,self.x,np.ones_like(self.z))

    def inside(self,p):
        return (np.abs(p)<=self.bounds[:,1]).all(1)


class TestPV(unittest.TestCase):
    def test_helix_axis(self):
        field=Swirl()
        result=trace(field,0,[.1,.1,0.],radius=3,extent=50,step=.5)
        xyz=np.array(result['points'])
        self.assertLess(np.max(np.abs(xyz[:,:2])),1e-6)
        self.assertGreater(np.ptp(xyz[:,2]),5.9)
        self.assertLess(result['residual'],1e-6)
        self.assertAlmostEqual(result['distance'],np.sqrt(.02)/.08,places=5)

    def test_no_swirl(self):
        field=Swirl()
        field.snapshot=lambda _: (field.x,field.y,field.z)
        with self.assertRaises(ValueError):
            trace(field,0,[0,0,0])

if __name__=='__main__':
    unittest.main()
