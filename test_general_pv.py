"""Regression and finite-difference checks for the generic differentiable PV."""
import unittest
import torch

from pv_compare.curve_loss import curve_loss
from pv_compare.general_pv import pv_intersections, scalar_pair, trace_pv, velocity_pair


def tensor(x):
    return torch.tensor(x, dtype=torch.float64)


def straight(z):
    return torch.stack((0*z, 0*z, z), 1)


def helix(a):
    def pair(p):
        x, y, z = p.unbind(1)
        u = torch.stack((a[0] + 0*z, 0*z, 1 + 0*z), 1)
        w = torch.stack((x - a[1]*z.sin(), y - a[2]*z.cos(), z), 1)
        return u, w
    return pair


def loop(radius):
    def pair(p):
        x, y, z = p.unbind(1)
        return straight(torch.ones_like(z)), torch.stack((x*x+y*y-radius**2, z, .5 + 0*z), 1)
    return pair


class TestPV(unittest.TestCase):
    def setUp(self):
        self.z = torch.linspace(-1., 1., 11, dtype=torch.double)
        self.s = straight(self.z)
        self.n = straight(torch.ones_like(self.z))
        self.a = tensor([.09, .21, .14]).requires_grad_()

    def test_two_fields_and_zero_column(self):
        # w vanishes at the central root, u still supplies the line direction.
        z, a = self.z, self.a
        expected = torch.stack((a[0]*z+a[1]*z.sin(), a[2]*z.cos(), z), 1)
        p = pv_intersections(helix(a), self.s, self.n).complete()
        torch.testing.assert_close(p, expected)
        self.assertTrue(torch.autograd.gradcheck(
            lambda k: pv_intersections(helix(k), self.s, self.n).complete(), (a,)))

    def test_column_gauge(self):
        def mixed(x):
            u, w = helix(self.a)(x)
            return -w*2., u*.4 + w*x[:, 2:]
        p = pv_intersections(helix(self.a), self.s, self.n).complete()
        q = pv_intersections(mixed, self.s, self.n).complete()
        torch.testing.assert_close(q, p, atol=1e-8, rtol=1e-8)
        gradient = lambda x: torch.autograd.grad(x.square().sum(), self.a)[0]
        torch.testing.assert_close(gradient(p), gradient(q))

    def test_planes_and_endpoints(self):
        def loss(k, motion):
            n = self.n + tensor([.25, -.3, 0.])
            s = self.s.clone()
            s[-1, 2] += k
            p = pv_intersections(helix(self.a), s, n, motion=motion).complete()
            return curve_loss(p, self.s[::2], sigma=.4)
        k = tensor(.08).requires_grad_()
        for mode in ("section", "shape"):
            self.assertTrue(torch.autograd.gradcheck(lambda v: loss(v, mode), (k,)))
        self.assertGreater(abs(float(torch.autograd.grad(loss(k, "shape"), k)[0])), 1e-5)

    def test_loss_and_normal_projection(self):
        def loss(k):
            p = pv_intersections(helix(k), self.s, self.n).complete()
            return curve_loss(p, self.s.flip(0)[::2], sigma=.42, tangent_weight=.2)
        self.assertTrue(torch.autograd.gradcheck(loss, (self.a,)))
        def points(k):
            return pv_intersections(helix(k), self.s, self.n, motion="normal").complete()
        t = pv_intersections(helix(self.a), self.s, self.n).tangent
        J = torch.autograd.functional.jacobian(points, self.a)
        torch.testing.assert_close((t[:, :, None] * J).sum(1), torch.zeros_like(J[:, 0]))

    def test_invalid_rows_and_failure_modes(self):
        zero = lambda p: (p*0., p*0.)
        bad = pv_intersections(zero, self.s, self.n)
        self.assertTrue((bad.status == 4).all() and bad.points.isnan().all())
        with self.assertRaises(ValueError):
            bad.complete()
        constant = lambda x: (torch.ones_like(x), torch.ones_like(x))
        self.assertTrue((pv_intersections(constant, self.s, self.n).status == 5).all())
        n = self.n.clone()
        n[0] = tensor([1, 0, 0])
        s = pv_intersections(helix(self.a * 0), self.s, n)
        self.assertEqual(s.status.tolist(), [6] + [0]*10)
        mask = lambda p: (*helix(self.a)(p), p[:, 2] > 0)
        s = pv_intersections(mask, self.s, self.n)
        self.assertTrue((s.status[self.z <= 0] == 3).all())
        self.assertTrue(torch.isfinite(torch.autograd.grad(s.points[s.valid].sum(), self.a)[0]).all())
        with self.assertRaises(ValueError):
            curve_loss(s.points, self.s, sigma=1.)

    def test_vortex_stagnation_and_vorticity(self):
        def vortex(p):
            x, y, z = p.unbind(1)
            return torch.stack((-y, x-self.a[0], 0*z), 1)
        seed = self.s + tensor([1, 0, 0])*self.a[0].detach()
        for kind in ("axis", "vorticity", "convective"):
            sol = pv_intersections(velocity_pair(vortex, criterion=kind), seed, self.n)
            if kind == "convective":
                self.assertTrue((sol.status == 4).all())
            else:
                g = torch.autograd.grad(sol.complete()[:, 0].mean(), self.a)[0]
                torch.testing.assert_close(g, tensor([1., 0., 0.]))

    def test_nonnormal_eigenvector_adapter(self):
        def points(k):
            def field(p):
                x, y, z = p.unbind(1)
                return torch.stack((-y + k[0]*z, 2*x + k[1]*z, k[2]*z + .5), 1)
            return pv_intersections(velocity_pair(field, criterion="axis"), self.s, self.n).complete()
        self.assertTrue(torch.autograd.gradcheck(points, (self.a,)))

    def test_scalar_hessian_pair(self):
        def points(a):
            def scalar(p):
                x, y, z = p.unbind(1)
                return z - (x-a[0]).square() - 2*(y-a[1]).square() + .05*z**3
            return pv_intersections(scalar_pair(scalar), self.s, self.n, backtracks=12).complete()
        p = points(self.a)
        torch.testing.assert_close(p[:, :2], self.a[:2].expand(len(p), 2))
        self.assertTrue(torch.autograd.gradcheck(points, (self.a,)))

    def test_direction_gauge_changes_between_batches(self):
        # Equivalent line fields may pick opposite signs in different SVD
        # batches. Row zero converges before the others so batch sizes vary.
        def pair(p):
            x, y, z = p.unbind(1)
            sign = 1 if len(x) == len(self.z) else -1
            u = straight(torch.ones_like(z))
            return u, sign * torch.stack((x-self.a[0], y, z+2), 1)
        seeds = self.s.clone()
        seeds[0, 0] = self.a[0].detach()
        points = pv_intersections(pair, seeds, self.n).complete()
        g = torch.autograd.grad(points[:, 0].mean(), self.a)[0]
        torch.testing.assert_close(g, tensor([1., 0., 0.]))

    def test_closed_continuation(self):
        radius = tensor(1.).requires_grad_()
        p = trace_pv(loop(radius), tensor([1, 0, 0]), tensor([0, 1, 0]),
                     step_size=.18, steps=45, closed=True).complete()
        self.assertTrue(32 < len(p) < 38)
        self.assertLess(float((p[0] - p[-1]).detach().norm()), .32)
        g = torch.autograd.grad(p.norm(dim=1).mean(), radius)[0]
        torch.testing.assert_close(g, tensor(1.))

    def test_arclength_invariance(self):
        p = tensor([[0,0,0], [1,.2,0], [1,2,1], [0,.1,1]]).requires_grad_()
        target = (p.detach() + tensor([.1,.3,0])).flip(0)
        for closed in (False, True):
            q = torch.stack((p[0], .98*p[0]+.02*p[1], p[1], p[2], p[3])).flip(0)
            r = q.roll(2, 0) if closed else q
            f = lambda x: curve_loss(x, target, sigma=.5, closed=closed, tangent_weight=.4)
            original, changed = f(p), f(r)
            torch.testing.assert_close(original, changed, atol=2e-12, rtol=0.)
            torch.testing.assert_close(torch.autograd.grad(original, p)[0],
                                       torch.autograd.grad(changed, p)[0], atol=1e-11, rtol=0.)
            self.assertLess(abs(float(curve_loss(p, r, sigma=.5, closed=closed).detach())), 1e-12)


if __name__ == "__main__":
    torch.set_num_threads(1)
    unittest.main()
