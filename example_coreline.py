"""Run with: python example_coreline.py (requires PyTorch 2.x)."""

import torch
from torch import nn

from differentiable_pv import trace_coreline


class SinusoidalVortex(nn.Module):
    """Coordinate field with one trainable sine amplitude and a known PV line."""

    def __init__(self, amplitude: float, axial_speed: float = 0.7):
        super().__init__()
        self.amplitude = nn.Parameter(torch.tensor(amplitude, dtype=torch.float64))
        self.axial_speed = axial_speed
        self.omega = 1.3

    def forward(self, xyz):
        x, y, z = xyz.unbind()
        return torch.stack((
            -self.omega * y,
            self.omega * (x - self.amplitude * z.sin()),
            z.new_tensor(self.axial_speed),
        ))

    def exact_xy(self, z):
        return torch.stack((
            self.amplitude * z.sin(),
            -(self.axial_speed / self.omega) * self.amplitude * z.cos(),
        ), dim=-1)


def main():
    velocity = SinusoidalVortex(0.35)
    seed = torch.tensor([0.13, 0.07, -1.0], dtype=torch.float64)
    normal = torch.tensor([0., 0., 1.], dtype=seed.dtype)
    options = dict(step_size=0.12, steps=20)
    points = trace_coreline(velocity, seed, normal, **options)

    with torch.no_grad():
        error = (points[:, :2] - velocity.exact_xy(points[:, 2])).norm(dim=1).max()
        reference = trace_coreline(SinusoidalVortex(0.48), seed, normal, **options)
    # Here the annotation and prediction have the same seed plane and tracing
    # convention, so their sample indices correspond.
    loss = (points - reference).square().sum(dim=1).mean()
    optimizer = torch.optim.SGD(velocity.parameters(), lr=0.5)
    loss.backward()
    print(f"Extracted {len(points)} points; max transverse error: {error.item():.3e}")
    print(f"Curve loss: {loss.item():.6g}; d(loss)/d(amplitude): {velocity.amplitude.grad.item():.6g}")
    optimizer.step()
    with torch.no_grad():
        updated = trace_coreline(velocity, seed, normal, **options)
        new_loss = (updated - reference).square().sum(dim=1).mean()
    print(f"After one gradient step: amplitude = {velocity.amplitude.item():.6g}, loss = {new_loss.item():.6g}")


if __name__ == "__main__":
    main()
