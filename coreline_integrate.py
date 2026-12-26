"""Batched independent Runge-Kutta integration of physical trajectories."""
import numpy as np
from scipy.integrate import RK45

# Use the same Dormand-Prince order-five update in both RK5 and RK45.
# Only RK45 evaluates its embedded fourth-order estimate and rejects steps.
RK4_A = ((), (.5,), (0, .5), (0, 0, 1))
RK4_B = (1/6, 1/3, 1/3, 1/6)
RK4_C = (0, .5, .5, 1)
RTOL = 1e-5
MAX_STEPS = 1200


def _slope(v, path):
    if path:
        return v
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)


def _step(field, velocity, p, s, dt, sign, method, path, atol):
    """Return the candidate, normalized local error, and stage validity per seed."""
    A, B, C = (RK4_A, RK4_B, RK4_C) if method == 'rk4' else (RK45.A, RK45.B, RK45.C)
    h = (sign*dt)[:, None]
    stages = []
    valid = np.ones(len(p), dtype=bool)
    for row, c in zip(A, C):
        q = p + h*sum(w*k for w,k in zip(row, stages) if w)
        valid &= field.inside(q)
        v = velocity(q, s+c*dt)
        if not path:
            valid &= np.linalg.norm(v, axis=1) > 1e-10
        stages.append(_slope(v, path))
    q = p + h*sum(w*k for w,k in zip(B, stages) if w)
    valid &= field.inside(q)
    err = np.zeros(len(p))
    if method == 'rk45':
        stages.append(_slope(velocity(q, s+dt), path))
        difference = h*sum(w*k for w,k in zip(RK45.E, stages) if w)
        # Relative to the displacement, so translating a dataset has no effect.
        scale = atol + RTOL*np.linalg.norm(q-p, axis=1)
        err = np.linalg.norm(difference, axis=1)/scale
    return q, err, valid


def integrate(field, i, seeds, mode, direction, length, intervals,
              method='rk45', step=None, *, arrays=False):
    """Use physical arc length for streams and physical time for paths.

    The path interval budget is per direction, and length caps total drawn
    arc length (half per branch for bidirectional integration).
    """
    if mode not in ('stream', 'path') or direction not in ('both', 'forward', 'backward'):
        raise ValueError('无效的积分方式')
    if method not in ('rk4','rk5','rk45'):
        raise ValueError('未知的积分方法')
    if not 1 <= intervals <= 16 or not 0 < length <= 10000:
        raise ValueError('积分范围超出限制')
    if not field.inside(seeds).all():
        raise ValueError('种子超出速度场范围')
    path = mode == 'path'
    if path and len(field.times) < 2:
        raise ValueError('稳态数据没有时间序列，请使用流线')
    spacing = float(min(field.spacing))
    if step is None:
        step = float(np.median(np.diff(field.times)))/12 if path else spacing*.65
    if not 0 < step <= 10000:
        raise ValueError('请输入大于零的有限步长')
    initial = field.sample(i, seeds)
    if not np.isfinite(initial).all() or np.max(abs(initial)) > 1e12:
        raise ValueError('种子落在无效速度区域')
    if getattr(field, 'accelerated', False):
        from coreline_kernels import run
        return run(field,i,seeds,path,direction,length,intervals,method,step,initial,arrays)
    lines = [[[*p, *v, field.times[i]]] for p, v in zip(seeds, initial)]
    arc_limit = length/(2 if direction=='both' else 1)
    adaptive = method == 'rk45'
    clipped = False
    rejected = 0
    for sign in (-1, 1):
        if (sign == -1 and direction == 'forward') or (sign == 1 and direction == 'backward'):
            continue
        points = seeds.copy()
        branches = [[] for _ in lines]
        remaining = np.full(len(seeds), arc_limit, float)
        budget = np.full(len(seeds), MAX_STEPS)
        suggestion = np.full(len(seeds), step, float)
        alive = np.ones(len(seeds), dtype=bool)
        for n in range(intervals if path else 1):
            if not alive.any():
                break
            a = i+sign*n
            b = a+sign if path else a
            if not 0 <= b < len(field.times) or (path and hasattr(field,'interval_available')
                                                 and not field.interval_available(a,b)):
                clipped = True
                break
            span = abs(field.times[b]-field.times[a]) if path else arc_limit

            def velocity(p, s):
                v = field.sample(a, p)
                if path:
                    v += (field.sample(b, p)-v)*(s/span)[:,None]
                return v

            # Never straddle a time snapshot, even when a user step is larger.
            progress = np.zeros(len(seeds))
            epsilon = max(1e-14, span*1e-12)
            while True:
                ids = np.flatnonzero(alive & (span-progress > epsilon))
                if not len(ids):
                    break
                s, p = progress[ids], points[ids]
                dt = np.minimum(span-s, suggestion[ids])
                q, err, valid = _step(field, velocity, p, s, dt, sign, method, path, 1e-4*spacing)
                budget[ids] -= 1
                if adaptive:
                    factor = np.clip(.9*np.maximum(err, 1e-14)**(-.2), .2, 5.)
                    retry = valid & (err > 1)
                    rejected += int(retry.sum())
                    suggestion[ids] = np.minimum(step, dt*factor)
                    if np.any(retry & (suggestion[ids] <= epsilon)):
                        raise ValueError('RK45 未能满足误差要求，请检查种子附近的速度场')
                    accepted = valid & ~retry
                else:
                    accepted = valid
                alive[ids[~valid]] = False
                take = ids[accepted]
                if len(take):
                    delta = q[accepted]-points[take]
                    advance = dt[accepted]
                    if path:
                        chord = np.linalg.norm(delta, axis=1)
                        ratio = np.minimum(1., remaining[take]/np.maximum(chord, 1e-30))
                        advance *= ratio
                        delta *= ratio[:,None]
                        remaining[take] -= chord*ratio
                        alive[take[remaining[take] <= 1e-12]] = False
                    points[take] += delta
                    progress[take] += advance
                    times = field.times[a]+sign*progress[take] if path else np.full(len(take),field.times[i])
                    vectors = velocity(points[take], progress[take])
                    for j, v, t in zip(take, vectors, times):
                        branches[j].append([*points[j], *v, t])
                exhausted = alive & (budget<=0)
                if exhausted.any():
                    clipped |= bool((progress[exhausted] < span-epsilon).any() or (path and n+1<intervals))
                    alive[exhausted] = False
        for j, branch in enumerate(branches):
            lines[j] = branch[::-1]+lines[j] if sign < 0 else lines[j]+branch
    return dict(lines=[np.asarray(line) for line in lines] if arrays else
                [np.asarray(line).round(11).tolist() for line in lines], clipped=bool(clipped),
                method=method, step=step, rejected=rejected)
