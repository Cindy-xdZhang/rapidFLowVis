"""Parameterization-invariant loss on open or closed polygonal curves in 3-D.

Integrate a Gaussian kernel against normalized arclength, optionally adding
unoriented tangent information. The measure is invariant under reversal and
reparameterization. Polygonal approximation and quadrature are separate errors.
"""
import math
import torch


def _measure(vertices, sigma, closed):
    if (vertices.ndim != 2 or vertices.shape[1] != 3 or len(vertices) < 2 + int(closed)
            or not vertices.is_floating_point() or not torch.isfinite(vertices).all()):
        raise ValueError("Expected one complete finite (N,3) polyline")
    start = vertices if closed else vertices[:-1]
    delta = (vertices.roll(-1, 0) if closed else vertices[1:]) - start
    length = delta.norm(dim=1)
    if not (length > 0).all():
        raise ValueError("Remove repeated vertices, including a repeated closing endpoint")
    # Composite eight-point Gauss-Legendre rule. The number of panels is
    # discrete. Both quadrature locations and normalized weights are live.
    panels = (length.detach() / (1.5 * sigma)).ceil().long().clamp_min(1)
    idx = torch.arange(len(start), device=start.device).repeat_interleave(panels)
    j = torch.arange(len(idx), device=start.device) - (panels.cumsum(0) - panels)[idx]
    positive = vertices.new_tensor([.1834346424956498, .525532409916329,
                                    .7966664774136267, .9602898564975363])
    weights = vertices.new_tensor([.362683783378362, .3137066458778873,
                                   .2223810344533745, .1012285362903763])
    nodes = .5 * (1 + torch.cat((-positive, positive)))
    u = ((j[:, None] + nodes) / panels[idx, None]).reshape(-1)
    mass = (length / panels)[idx, None] * weights.repeat(2) / (2 * length.sum())
    k = idx.repeat_interleave(8)
    points = start[k] + u[:, None] * delta[k]
    return points, mass.flatten(), (delta / length[:, None])[k]


def curve_loss(predicted, target, *, sigma, closed=False, tangent_weight=0., chunk=512):
    """sigma^2 times squared kernel distance between two arclength measures.

    Inputs may have different numbers of vertices and opposite orientations.
    For closed=True supply each loop once without repeating the first vertex.
    sigma is a fixed spatial bandwidth in coordinate units. tangent_weight in
    [0,1] blends the position kernel with the unoriented varifold kernel.
    Both polylines are differentiable. Cost is quadratic in quadrature nodes.
    """
    if not (math.isfinite(sigma) and sigma > 0 and 0 <= tangent_weight <= 1 and chunk > 0):
        raise ValueError("Invalid bandwidth, angular weight or chunk size")
    if predicted.dtype != target.dtype or predicted.device != target.device:
        raise ValueError("Match dtype and device")
    x, a, tx = _measure(predicted, sigma, closed)
    y, b, ty = _measure(target, sigma, closed)
    p, m = torch.cat((x, y)), torch.cat((a, -b))
    t = torch.cat((tx, ty))
    total = p.new_zeros(())
    for i in range(0, len(p), chunk):
        rows = slice(i, i + chunk)
        dist2 = (p[rows, None] - p[None]).square().sum(-1)
        K = torch.exp(-dist2 / (2 * sigma ** 2))
        if tangent_weight:
            K = K * (1 - tangent_weight + tangent_weight * (t[rows] @ t.T).square())
        total = total + m[rows] @ (K @ m)
    # No positivity clamp. At coincidence expect roundoff near zero.
    return sigma ** 2 * total
