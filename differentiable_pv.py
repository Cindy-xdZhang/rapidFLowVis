"""Differentiable, seeded 3-D Sujudi–Haimes vortex corelines in PyTorch.

velocity(x) maps one (3,) position to a (3,) velocity in physical coordinates.
For a snapshot of a time-dependent INR, close over time in this callable.
Default acceleration is convective: a = (D_x v) v. A supplied acceleration(x)
can include a time derivative. All derivatives of the field use autograd.
"""

import math
from collections.abc import Callable

import torch
from torch import Tensor
from torch.func import jacrev, jvp

Velocity = Callable[[Tensor], Tensor]


class CorelineError(RuntimeError):
    """The local branch could not be resolved from this seed and section."""


def material_acceleration(velocity_xt: Callable[[Tensor, Tensor], Tensor], x: Tensor, t: Tensor) -> Tensor:
    """Compute d_t v + (D_x v) v for a field velocity_xt(x, t) and scalar time."""
    v = velocity_xt(x, t)
    _, acceleration = jvp(velocity_xt, (x, t), (v, torch.ones_like(t)))
    return acceleration


def _pv_residual(velocity: Velocity, x: Tensor, min_swirl: float, acceleration: Velocity | None):
    def velocity_with_value(q):
        v = velocity(q)
        if v.shape != (3,):
            raise ValueError("velocity(x) must return one (3,) vector.")
        return v, v

    J, v = jacrev(velocity_with_value, has_aux=True)(x)
    spectrum = torch.linalg.eigvals(J)
    imaginary = spectrum.imag.abs()
    roundoff = 32 * torch.finfo(x.dtype).eps * J.detach().abs().max()
    if not (imaginary.max() > max(min_swirl, roundoff.item())).item():
        raise CorelineError("No resolved complex eigenvalue pair at the current iterate.")
    if acceleration is not None:
        a = acceleration(x)
        if a.shape != (3,):
            raise ValueError("acceleration(x) must return one (3,) vector.")
        return torch.linalg.cross(v, a)
    # In a swirling region, a parallel velocity must follow the unique real
    # eigendirection. This residual also has a first-order signal on stationary
    # vortex axes, where the derivative of v cross a would vanish.
    index = imaginary.argmin().reshape(1)
    real_eigenvalue = spectrum.real.gather(0, index)[0]
    return J @ v - real_eigenvalue * v


def _linearize(residual: Velocity, x: Tensor):
    # has_aux returns the residual and its spatial derivative at the same query.
    def with_value(q):
        r = residual(q)
        return r, r

    return jacrev(with_value, has_aux=True)(x)


def _chart(D: Tensor):
    pairs = ((0, 1), (1, 2), (2, 0))
    crosses = torch.stack([torch.linalg.cross(D[i], D[j]) for i, j in pairs])
    areas = torch.linalg.vector_norm(crosses.detach(), dim=1)
    k = int(areas.argmax())
    if not (areas[k] > 32 * torch.finfo(D.dtype).eps * D.detach().square().sum()):
        raise CorelineError("PV residual has fewer than two independent spatial constraints.")
    tangent = crosses[k] / torch.linalg.vector_norm(crosses[k])
    return pairs[k], tangent


def _direction(vector: Tensor) -> Tensor:
    length = torch.linalg.vector_norm(vector)
    if not (torch.isfinite(length) & (length > 0)).item():
        raise ValueError("The section normal must be finite and nonzero.")
    return vector / length


def _intersection(residual, seed, anchor, normal, tol, max_iter):
    # Numerically locate the root without retaining the Newton iteration graph.
    with torch.no_grad():
        x = seed.detach().clone()
        for _ in range(max_iter):
            D, r = _linearize(residual, x)
            (i, j), tangent = _chart(D)
            if abs(tangent @ normal) < 32 * torch.finfo(x.dtype).eps ** 0.5:
                raise CorelineError("The section is nearly tangent to the PV branch.")
            matrix = torch.stack((D[i], D[j], normal))
            section = (x - anchor) @ normal
            step = torch.linalg.solve(matrix, torch.stack((r[i], r[j], section)))
            # Check the omitted component as well, using the local spatial scale.
            if step.norm() <= tol and r.norm() <= tol * D.norm():
                break
            x = x - step
        else:
            raise CorelineError("Newton correction did not converge. Try a closer seed or smaller step.")

    if not torch.is_grad_enabled():
        return x
    # First-order implicit differentiation at the converged root. Anchor and
    # normal stay in the graph, including when an earlier tracing step made them.
    r = residual(x)
    g = torch.stack((r[i], r[j], (x - anchor) @ normal))
    return x - torch.linalg.solve(matrix.detach(), g - g.detach())


def trace_coreline(
    velocity: Velocity,
    seed: Tensor,
    normal: Tensor,
    *,
    step_size: float,
    steps: int,
    acceleration: Velocity | None = None,
    tol: float | None = None,
    max_iter: int = 20,
    min_swirl: float = 0.0,
) -> Tensor:
    """Return (steps+1, 3) ordered PV points on one regular vortex branch.

    The initial section passes through seed with the given normal. The first
    tangent is oriented toward normal. Later sections are perpendicular to the
    preceding tangent. Negate normal to trace the other direction. steps=0
    gives a differentiable intersection with the specified initial plane.

    By default, solve Jv = lambda_real v on the swirling branch. Supplying
    acceleration(x) instead solves v cross acceleration(x) = 0 using the
    same swirl filter on J. This can represent a different PV criterion. Its
    cross-product residual must have spatial rank two along the branch.

    step_size and tol are distances in the input coordinate system. min_swirl
    is a lower bound on the magnitude of the imaginary part of the complex
    eigenvalues (inverse time). Use a smooth, deterministic field defined
    throughout the region traced. Use torch.no_grad() for extraction only.
    The backward pass supports first-order derivatives of regular branches.
    """
    if seed.shape != (3,) or normal.shape != (3,):
        raise ValueError("seed and normal must each have shape (3,).")
    if seed.dtype not in (torch.float32, torch.float64):
        raise ValueError("Use float32 or float64 for the velocity field and seed.")
    if normal.dtype != seed.dtype or normal.device != seed.device:
        raise ValueError("normal and seed must have the same dtype and device.")
    if not torch.isfinite(seed).all():
        raise ValueError("seed must be finite.")
    if tol is None:
        tol = 1e-10 if seed.dtype == torch.float64 else 1e-5
    if not (math.isfinite(step_size) and step_size > 0 and math.isfinite(tol) and tol > 0):
        raise ValueError("step_size and tol must be finite and positive.")
    if not (steps >= 0 and max_iter >= 1 and math.isfinite(min_swirl) and min_swirl >= 0):
        raise ValueError("Require steps >= 0, max_iter >= 1 and a finite min_swirl >= 0.")

    def residual(x):
        return _pv_residual(velocity, x, min_swirl, acceleration)

    orientation = _direction(normal)
    x = _intersection(residual, seed, seed, orientation, tol, max_iter)
    points = [x]
    for _ in range(steps):
        D, _ = _linearize(residual, x)
        _, tangent = _chart(D)
        if (tangent @ orientation).detach() < 0:
            tangent = -tangent
        prediction = x + step_size * tangent
        x = _intersection(residual, prediction, prediction, tangent, tol, max_iter)
        points.append(x)
        orientation = tangent
    return torch.stack(points)
