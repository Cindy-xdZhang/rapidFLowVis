"""Local, first-order differentiable parallel vectors in 3-D (PyTorch).

pair(x) returns (u, w) or (u, w, admissible) on independent rows of x[N,3].
Neither column needs to be a velocity or to have a distinguished sign.
All lengths, including tolerance and step limits, use the coordinates of x.
"""
from dataclasses import dataclass
import math

import torch


def jacobian(y, x, *, graph=True):
    """Row-wise Jacobian. Allows components that are constant in space."""
    return torch.stack([
        torch.autograd.grad(c.sum(), x, create_graph=graph, retain_graph=True)[0]
        for c in (y + 0 * x[:, :1]).unbind(1)
    ], 1)


def velocity_pair(field, *, criterion="convective", swirl=False):
    """Examples of PV inputs. field is an INR or a GridField-like sampler.

    'convective' gives (v, Jv), 'vorticity' gives (v, curl v).
    'axis' gives (q_real(J), v) on the swirling branch, including v=0.
    The axis has its own implicit first derivative, including for nonnormal J.
    """
    if criterion not in ("convective", "vorticity", "axis"):
        raise ValueError("Unknown velocity criterion")

    def pair(x):
        if hasattr(field, "sample"):
            v, J = field.sample(x)
        else:
            v = field(x)
            J = jacobian(v, x)
        if criterion == "axis" or swirl:
            finite = torch.isfinite(J).all((1, 2))
            J = torch.where(finite[:, None, None], J, 0.)
            with torch.no_grad():
                spectrum = torch.linalg.eigvals(J)
                im = spectrum.imag.abs()
                ok = finite & (im.amax(1) > 1e-7 * J.abs().amax((1, 2)))
        else:
            ok = torch.ones(len(x), device=x.device, dtype=torch.bool)
        if criterion == "convective":
            return v, (J @ v.unsqueeze(2)).squeeze(2), ok
        if criterion == "vorticity":
            K = J - J.transpose(1, 2)
            return v, K[:, [2, 0, 1], [1, 2, 0]], ok

        with torch.no_grad():
            eye = torch.eye(3, dtype=x.dtype, device=x.device)
            lam = spectrum.real.gather(1, im.argmin(1, keepdim=True))
            A = J - lam[:, :, None] * eye
            q = torch.linalg.svd(A).Vh[:, 2, :, None]
            # Differentiate (J-lambda I) q = 0, q^T q = 1.
            H = x.new_zeros(len(x), 4, 4)
            H[:, :3, :3], H[:, :3, 3:], H[:, 3:, :3] = A, -q, q.mT
            H[~ok] = torch.eye(4, device=x.device, dtype=x.dtype)
            inv, info = torch.linalg.inv_ex(H)
            ok &= (info == 0) & torch.isfinite(inv).all((1, 2))
            inv[~ok] = 0
        direction = q - inv[:, :3, :3] @ ((J - J.detach()) @ q)
        return direction.squeeze(2), v, ok

    return pair


def scalar_pair(scalar):
    """Return (grad f, Hess(f) grad f). A ridge/valley needs extra filtering.

    scalar(x) returns one smooth value per point. Regular PV sensitivities
    use third spatial derivatives of f. Both fields vanish at critical points.
    """
    def pair(x):
        value = scalar(x).reshape(len(x), 1)
        grad = jacobian(value, x)[:, 0]
        hess = jacobian(grad, x)
        return grad, (hess @ grad.unsqueeze(-1)).squeeze(-1)
    return pair


def _matrix(pair, x):
    values = pair(x)
    u, w = values[:2]
    if u.shape != x.shape or w.shape != x.shape:
        raise ValueError("Each field must return (N,3), including constant fields")
    M = torch.stack((u, w), 2)
    valid = torch.isfinite(M).all((1, 2))
    if len(values) == 3:
        valid = valid & values[2].reshape(len(x))
    elif len(values) != 2:
        raise ValueError("Expected (u,w) or (u,w,valid)")
    return torch.where(valid[:, None, None], M, 0.), valid


@dataclass
class PVResult:
    points: torch.Tensor
    valid: torch.Tensor
    tangent: torch.Tensor
    transverse: torch.Tensor     # |t dot n|
    pair_sv: torch.Tensor        # singular values of [u,w]
    spatial_sv: torch.Tensor     # singular values of D
    status: torch.Tensor         # keys in STATUS below

    def complete(self):
        """Refuse to bridge a missing intersection with an artificial segment."""
        if not self.valid.all():
            raise ValueError("Incomplete PV curve. Inspect status and split valid runs explicitly.")
        return self.points


STATUS = {0: "ok", 1: "iteration limit", 2: "outside domain or trust region",
          3: "field rejected", 4: "rank-zero pair or weak signal",
          5: "spatial rank loss", 6: "tangent section", 7: "line search stalled"}


def _local(pair, pos, n, rtol, min_signal, *, attach=False):
    # Orthogonal normal coordinates to the rank-one matrix manifold.
    # Recompute bases each iteration, freeze them in each linearization.
    x = pos.detach().requires_grad_()
    M, ok = _matrix(pair, x)
    U, s, Vh = torch.linalg.svd(M.detach(), full_matrices=True)
    Q, z = U[:, :, 1:].mT, Vh[:, 1, :, None]
    r = (Q @ M @ z).squeeze(2)
    D = jacobian(r, x, graph=False)
    with torch.no_grad():
        finite = torch.isfinite(D).all((1, 2))
        left, b, right = torch.linalg.svd(torch.where(finite[:, None, None], D, 0.))
        t = right[:, 2]
        c = (t * n).sum(1)
        regular = finite & (b[:, 1] > rtol * b[:, 0])
        status = torch.zeros(len(pos), device=pos.device, dtype=torch.long)
        status[c.abs() <= rtol] = 6
        status[~regular] = 5
        status[s[:, 0] <= min_signal] = 4
        status[~ok] = 3
        inv = torch.where(regular[:, None], b.reciprocal(), 0.)
        lift = (right[:, :2].mT * inv[:, None, :]) @ left.mT
        return status, r if attach else r.detach(), lift, t, c, s, b


def _motion(lift, t, c, residual, n, plane):
    dx = -(lift @ residual.unsqueeze(2)).squeeze(2)
    shift = (plane + (dx * n).sum(1)) / c
    return dx, dx - t * shift[:, None]


def _search(pair, pos, delta, plane, n, sigma, scale, bounds, backtracks):
    # Decrease distance to rank one and to the plane in fixed local units.
    merit = sigma.square() + (scale*plane).square()
    accepted = torch.zeros_like(merit, dtype=torch.bool)
    for _ in range(backtracks+1):
        ids, = torch.where(~accepted)
        if not len(ids):
            break
        trial = pos[ids] + delta[ids]
        inside = torch.isfinite(trial).all(1)
        if bounds is not None:
            inside &= ((trial >= bounds[0]) & (trial <= bounds[1])).all(1)
        j = ids[inside]
        if len(j):
            with torch.enable_grad():
                M, ok = _matrix(pair, trial[inside].requires_grad_())
            s = torch.linalg.svdvals(M.detach())[:, 1]
            gap = plane[j] + (delta[j] * n[j]).sum(1)
            accepted[j] = ok & (s.square() + (scale[j]*gap).square() < merit[j])
        delta[~accepted] *= .5
    return accepted, delta


def pv_intersections(pair, seeds, normals, *, initial=None, bounds=None,
                     max_step=1., max_distance=math.inf, iterations=24,
                     tolerance=None, rtol=1e-7, min_signal=0., motion="section",
                     backtracks=0, relative_tolerance=None):
    """Solve PV on ordered planes n.(x-seed)=0, one local root per row.

    initial changes the starting iterate only. bounds=(lower, upper) is optional.
    Set backtracks>0 for a monotone line search from less accurate seeds.
    relative_tolerance additionally checks sigma_2(M)/sigma_1(M) before
    attaching gradients. None preserves the v4 stopping rule for replication.
    motion='section' differentiates the discrete intersections exactly to first
    order, including plane parameters. 'shape' uses normal motion in the interior
    and section motion at both endpoints of ONE open curve. 'normal' uses only
    normal motion (e.g. a closed loop). The latter two discretize a shape
    derivative. 'none' or torch.no_grad() returns detached points.
    The trace, choice of branch, masks, and iteration count are discrete.
    """
    if seeds.ndim != 2 or seeds.shape[1] != 3 or normals.shape != seeds.shape or not len(seeds):
        raise ValueError("Expected nonempty (N,3) seeds and normals")
    if seeds.dtype not in (torch.float32, torch.float64) or normals.dtype != seeds.dtype:
        raise ValueError("Use matching float32 or float64 tensors")
    if motion not in ("section", "normal", "shape", "none"):
        raise ValueError("Unknown motion")
    if tolerance is None:
        tolerance = 1e-10 if seeds.dtype == torch.float64 else 1e-5
    if relative_tolerance is not None and not 0 < relative_tolerance < 1:
        raise ValueError("relative_tolerance must be in (0,1)")
    if not (tolerance > 0 and 0 < rtol < 1 and iterations >= 1 and min_signal >= 0
            and max_step > 0 and max_distance > 0 and backtracks >= 0):
        raise ValueError("Invalid tolerance or solver limits")
    anchor = seeds.detach()
    pos = (seeds if initial is None else initial).detach().clone()
    if (pos.shape != seeds.shape or pos.dtype != seeds.dtype or pos.device != seeds.device
            or normals.device != seeds.device or not torch.isfinite(anchor).all()):
        raise ValueError("Invalid anchors or initial positions")
    nlen = normals.norm(dim=1, keepdim=True)
    if not (torch.isfinite(nlen) & (nlen > 0)).all():
        raise ValueError("Plane normals must be finite and nonzero")
    unit = normals / nlen
    n = unit.detach()
    N = len(pos)
    status = torch.ones(N, dtype=torch.long, device=pos.device)
    tangent = torch.full_like(pos, math.nan)
    cos = seeds.new_full((N,), math.nan)
    pair_sv, spatial_sv = [seeds.new_full((N, 2), math.nan) for _ in range(2)]
    for _ in range(iterations):
        inside = torch.isfinite(pos).all(1) & ((pos - anchor).norm(dim=1) <= max_distance)
        if bounds is not None:
            inside &= ((pos >= bounds[0]) & (pos <= bounds[1])).all(1)
        status[(status == 1) & ~inside] = 2
        ids, = torch.where(status == 1)
        if not len(ids):
            break
        with torch.enable_grad():
            code, r, L, t, c, s, b = _local(pair, pos[ids], n[ids], rtol, min_signal)
        tangent[ids], cos[ids], pair_sv[ids], spatial_sv[ids] = t, c, s, b
        plane = ((pos[ids] - anchor[ids]) * n[ids]).sum(1)
        _, dx = _motion(L, t, torch.where(code == 0, c, 1.), r, n[ids], plane)
        size = dx.norm(dim=1)
        done = (code == 0) & (size <= tolerance) & (s[:, 1] <= tolerance * b[:, 0])
        if relative_tolerance is not None:
            done &= s[:, 1] <= relative_tolerance * s[:, 0]
        moving = (code == 0) & ~done
        status[ids] = torch.where(moving, 1, code)
        scale = (max_step / size[moving]).clamp_max(1.)
        delta = dx[moving] * scale[:, None]
        j = ids[moving]
        if backtracks and len(j):
            accept, delta = _search(pair, pos[j], delta, plane[moving], n[j], s[moving, 1],
                                    b[moving, 0], bounds, backtracks)
            status[j[~accept]] = 7
            j, delta = j[accept], delta[accept]
        pos[j] += delta

    valid = status == 0
    points = torch.full_like(pos, math.nan)
    root = pos[valid]
    if motion != "none" and torch.is_grad_enabled() and valid.any():
        # Rebuild the lift AND residual from the same final evaluation. A
        # direction field (e.g. q_real) can change sign between Newton batches.
        code, r, L, t, c, s, b = _local(pair, root, n[valid], rtol, min_signal, attach=True)
        if (code != 0).any():
            raise RuntimeError("Regularity changed at backward attachment. Check field determinism.")
        g = r - r.detach()
        h = ((root - seeds[valid]) * unit[valid]).sum(1)
        normal, section = _motion(L, t, c, g, n[valid], h - h.detach())
        if motion == "shape":
            edge = torch.zeros_like(valid)
            edge[0] = edge[-1] = True
            shift = torch.where(edge[valid, None], section, normal)
        else:
            shift = section if motion == "section" else normal
        root = root + shift
    points[valid] = root
    return PVResult(points, valid, tangent, cos.abs(), pair_sv, spatial_sv, status)


def trace_pv(pair, seed, normal, *, step_size, steps, closed=False, bounds=None,
             tolerance=None, rtol=1e-7, min_signal=0.):
    """Predict/correct one oriented branch from a single seed.

    Open: take exactly 'steps' advances. Closed: stop at the first oriented
    return within 0.75 step, or raise if the step budget is exhausted. Use a
    step small relative to curvature radius and separation from other arcs.
    The chosen sections are frozen for backward. Interior/loop vertices use
    normal motion. The ends of an open trace move in its two frozen end planes.
    For specified physical endpoints, prefer pv_intersections with given planes.
    """
    if not (math.isfinite(step_size) and step_size > 0 and steps >= 1):
        raise ValueError("Expected positive step_size and steps")
    options = dict(bounds=bounds, max_step=step_size, tolerance=tolerance,
                   rtol=rtol, min_signal=min_signal)
    positions, planes = [], []
    with torch.no_grad():
        query, direction = seed, normal
        for i in range(steps + 1):
            sol = pv_intersections(pair, query[None], direction[None], motion="none",
                                   max_distance=step_size if i else math.inf, **options)
            if not sol.valid[0]:
                raise RuntimeError(f"PV trace stopped at step {i}: {STATUS[int(sol.status[0])]}")
            x, t = sol.points[0], sol.tangent[0]
            if t @ direction < 0:
                t = -t
            if i == 0:
                first_t = t
            if closed and i >= 4 and (x - positions[0]).norm() < .75 * step_size and t @ first_t > .8:
                break
            positions.append(x)
            planes.append(direction)
            query, direction = x + step_size * t, t
        else:
            if closed:
                raise RuntimeError("No oriented return within the step budget")
    return pv_intersections(pair, torch.stack(positions), torch.stack(planes),
                            motion="normal" if closed else "shape", **options)
