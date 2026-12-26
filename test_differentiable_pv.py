import unittest

import torch
from torch import nn

from differentiable_pv import CorelineError, material_acceleration, trace_coreline
from example_coreline import SinusoidalVortex


class CorelineTests(unittest.TestCase):
    def setUp(self):
        self.seed = torch.tensor([0.10, 0.08, -0.7], dtype=torch.float64)
        self.up = torch.tensor([0., 0., 1.], dtype=self.seed.dtype)

    def test_curved_and_stationary_axes(self):
        for speed in (0.7, 0.0):
            with self.subTest(speed=speed):
                field = SinusoidalVortex(0.35, axial_speed=speed)
                points = trace_coreline(field, self.seed, self.up, step_size=0.12, steps=10)
                torch.testing.assert_close(points[:, :2], field.exact_xy(points[:, 2]), atol=1e-10, rtol=0)
                self.assertTrue((points[1:, 2] > points[:-1, 2]).all())
                derivative, = torch.autograd.grad(points[0, 0], field.amplitude)
                torch.testing.assert_close(derivative, self.seed[2].sin())
                if speed == 0:
                    torch.testing.assert_close(field(points[0]), torch.zeros_like(self.seed), atol=1e-10, rtol=0)

    def test_whole_trace_gradient_in_nonlinear_inr(self):
        with torch.random.fork_rng():
            torch.manual_seed(43)
            net = nn.Sequential(nn.Linear(3, 6), nn.Tanh(), nn.Linear(6, 3)).double()

        def field(xyz):
            x, y, z = xyz.unbind()
            return torch.stack((-1.3*y, 1.3*x, 0.7 + 0.14*z + 0.05*z.sin())) + 0.2*net(xyz)

        def objective():
            normal = self.seed.new_tensor([0.2, -0.1, 1.0])
            points = trace_coreline(field, self.seed, normal, step_size=0.16, steps=7)
            return (points[-1] - self.seed.new_tensor([0.2, -0.13, 0.8])).square().sum()

        params = tuple(net.parameters())
        original = [p.detach().clone() for p in params]
        generator = torch.Generator().manual_seed(2)
        direction = [torch.randn(p.shape, generator=generator, dtype=p.dtype) for p in params]
        derivs = torch.autograd.grad(objective(), params)
        autodiff = sum((g * d).sum() for g, d in zip(derivs, direction))
        h = 1e-5
        values = []
        with torch.no_grad():
            for shift in (h, -h):
                for p, v, d in zip(params, original, direction):
                    p.copy_(v + shift*d)
                values.append(objective())
        finite_difference = (values[0] - values[1]) / (2*h)
        self.assertGreater(abs(finite_difference.item()), 1e-4)
        torch.testing.assert_close(autodiff, finite_difference, atol=1e-8, rtol=1e-6)

    def test_material_acceleration_changes_pv_line(self):
        beta = self.seed.new_tensor(0.4, requires_grad=True)
        t = self.seed.new_tensor(0.2)
        omega = 1.3

        def field(xyz, time):
            x, y, z = xyz.unbind()
            return torch.stack((-omega*y + beta*time, omega*x, z.new_tensor(0.7)))

        options = dict(step_size=0.12, steps=3)
        points = trace_coreline(lambda x: field(x, t), self.seed, self.up,
                                acceleration=lambda x: material_acceleration(field, x, t), **options)
        expected = torch.stack((beta / omega**2, beta*t / omega))
        torch.testing.assert_close(points[:, :2], expected.expand_as(points[:, :2]))
        derivative, = torch.autograd.grad(points[-1, 0], beta)
        torch.testing.assert_close(derivative, self.seed.new_tensor(1 / omega**2))
        convective = trace_coreline(lambda x: field(x, t), self.seed, self.up, **options)
        torch.testing.assert_close(convective[:, 0], torch.zeros_like(convective[:, 0]))

    def test_rejects_nonswirling_field_and_tangent_section(self):
        with self.assertRaisesRegex(CorelineError, "complex eigenvalue"):
            trace_coreline(lambda x: x*self.up.new_tensor([1., -1., 0.5]), self.seed,
                           self.up, step_size=0.1, steps=0)
        with self.assertRaisesRegex(CorelineError, "tangent"):
            trace_coreline(SinusoidalVortex(0.0), self.seed, self.up.roll(1),
                           step_size=0.1, steps=0)

    def test_float32_reverse_direction_without_backward_graph(self):
        field = SinusoidalVortex(0.35).float()
        with torch.no_grad():
            line = trace_coreline(field, self.seed.float(), -self.up.float(), step_size=0.1, steps=3)
        self.assertFalse(line.requires_grad)
        self.assertTrue((line[1:, 2] < line[:-1, 2]).all())
        torch.testing.assert_close(line[:, :2], field.exact_xy(line[:, 2]), atol=2e-5, rtol=0)


if __name__ == "__main__":
    unittest.main()
