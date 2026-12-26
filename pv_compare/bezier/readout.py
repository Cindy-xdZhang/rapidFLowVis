"""Shared pvBezier section readout without training data or script side effects."""
from time import perf_counter
import numpy as np
from scipy.spatial import cKDTree
import torch
if __package__:
    from .native import extract
    from .subdivision import subdivide
    from ..general_pv import velocity_pair
else:
    from native import extract
    from subdivision import subdivide
    from general_pv import velocity_pair

EYE = np.eye(3,dtype=int)


def region(shape, h, q, radius=4.):
    """Union of boxes intersecting 4h query balls. Require six cubic faces.
    Positive boundary faces are the minimal faces of auxiliary cells.
    """
    xyz = np.indices(np.array(shape)-1, dtype=np.int32).reshape(3,-1).T
    dist, _ = cKDTree(q).query((xyz+.5)*h)
    xyz = xyz[dist <= radius+.5*np.linalg.norm(h)]
    # Exact box-ball test in physical coordinates.
    delta = np.abs((xyz[:, None]+.5)*h-q[None])-h*.5
    xyz = xyz[(np.maximum(delta, 0.)**2).sum(2).min(1) <= radius**2]
    if len(xyz) == 0:
        raise ValueError('empty ROI')
    faces = {}
    for c in xyz:
        faces[tuple(c)] = 7
        for a in range(3):
            s = tuple(c+EYE[a])
            faces[s] = faces.get(s, 0) | (1 << a)
    return xyz, np.array([(*c, m) for c, m in faces.items()], np.int32)


def evaluate(field, points):
    if not len(points):
        return np.zeros(0, bool), np.empty(0)
    x = torch.as_tensor(points, dtype=torch.double).requires_grad_()
    v, a, ok = velocity_pair(field, swirl=True)(x)
    r = torch.linalg.cross(v, a).norm(dim=1).detach().numpy()
    return ok.numpy(), r


def segments(voxels, cells, roots, swirl, pending=None):
    """Conservative local readout. Never choose a pairing in a multi-root voxel."""
    lookup = {}
    for i, row in enumerate(roots):
        c = cells[int(row[0]), :3]
        for key in (tuple(c), tuple(c-EYE[int(row[1])])):
            lookup.setdefault(key, []).append(i)
    pairs = []
    ambiguous = single = rejected = 0
    for c in voxels:
        ids = lookup.get(tuple(c), [])
        unique = []
        for j in ids:
            if all(np.linalg.norm(roots[j,2:5]-roots[k,2:5]) > 1e-7 for k in unique):
                unique.append(j)
        if len(unique) == 2:
            if swirl[unique].all():
                pairs.append(unique)
            else:
                rejected += 1
        elif len(unique) > 2:
            ambiguous += 1
            if pending is not None:
                pending.append((c, np.zeros(3), unique))
        elif len(unique) == 1:
            single += 1
    seg = roots[np.array(pairs, dtype=int).reshape(-1, 2), 2:5]
    return seg, dict(segments=len(seg), ambiguous=ambiguous, single=single, nonswirl=rejected)


def hits(seg, q, n, radius=4.):
    """Same selection rule as vtk_transfer.plane_hits. No distance to truth used."""
    points = np.full_like(q, np.nan)
    multi = np.zeros(len(q), int)
    a, b = seg[:, 0], seg[:, 1]
    for i, (x, t) in enumerate(zip(q, n)):
        l, r = (a-x)@t, (b-x)@t
        keep = (l*r <= 0) & (np.abs(l-r) > 1e-12)
        z = a[keep]+(b[keep]-a[keep])*(l[keep]/(l[keep]-r[keep]))[:, None]
        dist = np.linalg.norm(z-x, axis=1)
        if (dist <= radius).any():
            points[i] = z[np.argmin(dist)]
            multi[i] = len(np.unique(np.round(z[dist <= radius], 7), axis=0))
    return points, multi


def clip(v, field, q, n, roi=None, depth=0, *, radius=4.):
    start = perf_counter()
    h = field.spacing.numpy()
    if roi is None:
        roi = region(v.shape[:3], h, q.numpy(), radius)
    voxels, cells = roi
    t = perf_counter()
    # Match GridField's clamped outer stencil. Positive faces use a neighbour.
    if (cells[:, :3] < 1).any() or (cells[:, :3] >= np.array(v.shape[:3])-2).any():
        padded = np.pad(v.numpy(), [(1,2)]*3+[(0,0)], mode='edge')
        roots, stats = extract(padded, h, cells+[1,1,1,0])
        roots[:, 2:5] -= h
    else:
        roots, stats = extract(v.numpy(), h, cells)
    swirl, residual = evaluate(field, roots[:, 2:5])
    pending = []
    seg, counts = segments(voxels, cells, roots, swirl, pending)
    details = {}
    if depth:
        from functools import partial
        seg, details, subcounts = subdivide(v.numpy(), field, roots, swirl,
                                             pending, seg, q, n, depth, evaluate, partial(hits,radius=radius))
        counts.update(subcounts)
    points, num = hits(seg, q.numpy(), n.numpy(),radius)
    end = perf_counter()
    stats.update(counts, voxels=len(voxels), multi=int((num > 1).sum()),
                 swirl=int(swirl.sum()), check_max=residual.max(initial=0),
                 poly_max=roots[:, 5].max(initial=0),
                 roi_ms=1000*(t-start), adapter_ms=1000*(end-t),
                 wall_ms=1000*(end-start))
    return points, stats, dict(cells=cells, roots=roots, swirl=swirl, residual=residual,
                               segments=seg, multiplicity=num, **details)
