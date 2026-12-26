import unittest
import numpy as np
from coreline_flow import Field, FlowTools, domain_seeds, integrate, display_line


class Ramp(Field):
    """u = 1 + t, v=w=0, uniform in space with nonuniform snapshot times."""
    def __init__(self):
        self.bounds = np.array([[-5., 5.]]*3)
        self.spacing = np.ones(3)
        self.times = np.array([0., .25, 1.])

    def snapshot(self, i):
        return tuple(np.full((11,11,11), x) for x in (1+self.times[i],0.,0.))


class TestFlow(unittest.TestCase):
    def test_sample_glyph_at_vertex_time(self):
        f = Ramp()
        tools = FlowTools({}, lambda key: None)
        tools.velocity = lambda *args, **kwargs: (f, 1)
        times = [.625, 0., .25, 1., .125]
        body = dict(key='ramp',points=[[0.,0.,0.]]*len(times),times=times)
        vectors = tools.run('sample',body,arrays=True)['vectors']
        np.testing.assert_allclose(vectors[:,0], 1+np.array(times))
        np.testing.assert_allclose(vectors[:,1:], 0.)
        for invalid in (times[:-1], [1.1]*5, [np.nan]*5, [[0.]]*5):
            with self.assertRaises(ValueError):
                tools.run('sample',dict(body,times=invalid))

    def test_domain_from_glyphs_preserves_positions(self):
        f = Ramp()
        tools = FlowTools({}, lambda key: None)
        tools.velocity = lambda *args, **kwargs: (f, 1)
        opts = dict(key='ramp',mode='stream',direction='forward',length=.6,intervals=1,
                    points=[[.11,.2,.3],[-.4,.1,.8]],count=402,offset=400,seeding='explicit')
        result = tools.run('domain',opts)
        self.assertEqual([line[0][:3] for line in result['lines']],opts['points'])
        self.assertEqual(result['lines'],tools.run('integrate',opts)['lines'])
        for invalid in (dict(count=401),dict(count=8001),dict(offset=-1),
                        dict(points=opts['points']*201,offset=0)):
            with self.assertRaises(ValueError):
                tools.run('domain',dict(opts,**invalid))

    def test_domain_batches(self):
        f = Ramp()
        for n in (400,800,1800,4000,8000):
            blocks = [domain_seeds(f.bounds,n,12,k) for k in range(0,n,400)]
            cloud = np.concatenate(blocks)
            self.assertEqual(cloud.shape,(n,3))
            self.assertTrue(f.inside(cloud).all())
            self.assertEqual(len(np.unique(cloud,axis=0)),n)
            np.testing.assert_allclose(blocks[0], domain_seeds(f.bounds,400,12,0))
            self.assertFalse(np.array_equal(blocks[0], domain_seeds(f.bounds,400,13,0)))
        for params in [(401,0,0),(400,-1,0),(400,3,400)]:
            with self.assertRaises(ValueError):
                domain_seeds(f.bounds,*params)

    def test_shared_integration(self):
        f = Ramp()
        f.match = lambda frame: 1
        tools = FlowTools({},lambda key:dict(flow=key))
        tools.load = lambda flow: f
        for mode in ['stream','path']:
            opts=dict(key='ramp',mode=mode,direction='both',method='rk45',intervals=1,length=.8,
                      count=400,batch=1,offset=0)
            domain = tools.run('domain', opts)
            single = tools.run('integrate', dict(opts,points=domain_seeds(f.bounds,400,1,0)[:1]))
            self.assertEqual(domain['lines'][0],single['lines'][0])
            self.assertEqual(domain['step'],single['step'])
            self.assertEqual(len(domain['lines']),400)

    def test_display_thinning(self):
        line = [[i,0,0,1,0,0,i/10] for i in range(130)]
        display = display_line(line,[17,0,0],24)
        self.assertLessEqual(len(display),24)
        self.assertEqual((display[0],display[-1]),(line[0],line[-1]))
        self.assertIn(line[17],display)

    def test_method_order_and_adaptive_rejections(self):
        # x' = 6x. A single large interval exposes the different RK updates.
        f = Ramp()
        f.times = np.array([0., 1.])
        f.spacing = np.full(3,.01)
        f.sample = lambda i,p: p*6
        def solve(method):
            return integrate(f,0,np.array([[.001,0.,0.]]),'path','forward',2.,1,
                             method=method,step=1.)
        a,b,c = [solve(m) for m in ('rk4','rk5','rk45')]
        self.assertEqual(len(a['lines'][0]),2)
        self.assertEqual(len(b['lines'][0]),2)
        self.assertGreater(c['rejected'],0)
        exact = .001*np.exp(6)
        errors = [abs(res['lines'][0][-1][0]-exact) for res in (a,b,c)]
        self.assertGreater(errors[0],errors[1])
        self.assertGreater(errors[1],errors[2])
        self.assertLess(errors[2],.0002)

    def test_step_and_arc_limits(self):
        f=Ramp()
        for method in ('rk4','rk5','rk45'):
            res=integrate(f,1,np.zeros((1,3)),'stream','forward',.73,1,method,.2)
            np.testing.assert_allclose(np.diff(np.array(res['lines'][0])[:,0]),[.2,.2,.2,.13])
            res=integrate(f,1,np.zeros((1,3)),'path','forward',.42,1,method,.08)
            line=np.array(res['lines'][0])
            self.assertAlmostEqual(line[-1,0],.42)
            self.assertLessEqual(max(np.diff(line[:,6])),.08000001)
        self.assertEqual(integrate(f,0,np.zeros((1,3)),'stream','both',.1,1)['method'],'rk45')
        for step in (0,-1,np.nan,np.inf):
            with self.assertRaises(ValueError):
                integrate(f,0,np.zeros((1,3)),'stream','both',1.,1,step=step)

    def test_pathline(self):
        f = Ramp()
        result = integrate(f, 1, np.zeros((1,3)), 'path','both',4.,2)
        line = np.asarray(result['lines'][0])
        t = line[:,6]
        self.assertEqual((t[0],t[-1]),(0.,1.))
        np.testing.assert_allclose(line[:,0], t+t*t/2-(.25+.25**2/2),atol=1e-8)
        np.testing.assert_allclose(line[:,3],1+t)
        self.assertTrue(np.all(np.diff(t)>0))

    def test_streamline(self):
        f = Ramp()
        line = np.array(integrate(f, 1, np.zeros((1,3)), 'stream','both',2.,1)['lines'][0])
        np.testing.assert_allclose(line[[0,-1],0],[-1,1])
        self.assertTrue(np.all(line[:,6]==.25))

    def test_spatial_interpolation(self):
        f=Ramp()
        f.snapshot=lambda _:tuple(np.indices((11,11,11))[::-1])
        p=np.array([[.12,1.2,-.6],[.51,-2.2,-1.3]])
        np.testing.assert_allclose(f.sample(0,p),p+5)

    def test_bounds(self):
        f=Ramp()
        line=integrate(f,1,np.array([[4.99,0.,0.]]),'stream','forward',2,1)['lines'][0]
        self.assertEqual(len(line),1)
        with self.assertRaises(ValueError):
            integrate(f,1,np.array([[10,0,0]]),'stream','both',2,1)
        f.times=np.array([0.])
        with self.assertRaises(ValueError):
            integrate(f,0,np.zeros((1,3)),'path','both',2,1)


if __name__ == '__main__':
    unittest.main()
