"""Thin checked wrapper around the MIT pvBezier reference implementation."""
import ctypes as C
import os
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
import threading
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BUILD = Path(os.environ.get('PVB_BUILD', ROOT / 'tmp' / 'build_pvb'))
OUT = Path(os.environ.get('PVB_OUT', ROOT / 'output' / 'bezier')).resolve()
SOLVERS = ['projection', 'component', 'bisection', 'newton', 'hybrid']
INTERP = ['bilinear', 'bicubic', 'derived']


@lru_cache(None)
def library():
    name = 'pvb.dll' if os.name == 'nt' else 'libpvb.so'
    path = next((p for p in [BUILD/name, BUILD/'Release'/name] if p.exists()), BUILD/name)
    return C.CDLL(str(path))


@lru_cache(None)
def api():
    fn = library().extract
    integer = np.ctypeslib.ndpointer(dtype=np.int32, flags='C_CONTIGUOUS')
    real = np.ctypeslib.ndpointer(dtype=np.float64, flags='C_CONTIGUOUS')
    fn.argtypes = [C.c_int]*4+[integer]*2+[real]*5+[C.c_double]*2
    fn.restype = C.c_int
    return fn


def interior(grid, h, cells, cuts):
    """Three internal planes per cell, local cut parameters in (0,1)."""
    v = np.ascontiguousarray(grid, dtype=np.float64)
    h = np.ascontiguousarray(h, dtype=np.float64)
    c = np.ascontiguousarray(cells, dtype=np.int32)
    t = np.ascontiguousarray(cuts, dtype=np.float64)
    shape = np.array(v.shape[:3], dtype=np.int32)
    if (v.ndim != 4 or v.shape[-1] != 3 or h.shape != (3,) or not (h > 0).all()
            or not np.isfinite(h).all() or not np.isfinite(v).all()
            or c.shape != (len(c), 4) or t.shape != (len(c), 3)
            or (c[:,:3] < 1).any() or (c[:,:3] >= shape-2).any()
            or not ((0 < t) & (t < 1)).all()):
        raise ValueError('invalid cut parameters or stencil')
    fn = library().interior
    integer = np.ctypeslib.ndpointer(dtype=np.int32, flags='C_CONTIGUOUS')
    real = np.ctypeslib.ndpointer(dtype=np.float64, flags='C_CONTIGUOUS')
    fn.argtypes = [C.c_int]*2+[integer]*2+[real]*5
    fn.restype = C.c_int
    cap = max(64, 8*len(c))
    stats = np.empty(1)
    while True:
        out = np.empty((cap,6))
        n = worker().submit(fn, len(c), cap, shape, c, h, v, t, out, stats).result()
        if n != -1:
            break
        cap *= 2
    if n < 0 or not np.isfinite(out[:n]).all():
        raise RuntimeError(f'pvBezier cut error {n}')
    return out[:n].copy(), stats[0]


@lru_cache(None)
def worker():
    # Windows Python has a small default stack. Recursion copies degree-9 patches.
    old = threading.stack_size(32 << 20)
    try:
        pool = ThreadPoolExecutor(1)
        pool.submit(int, 0).result()
    finally:
        threading.stack_size(old)
    return pool


def extract(grid, spacing, cells, solver='projection', interp='derived', acc=None,
            eps=1e-10, width=1e-10):
    """Cells are [i,j,k,mask] with bits 1,2,4 for the x-,y-,z-min faces.
    Returns [cell row, axis, x, y, z, polynomial residual] and timing/counters.
    All positions are relative to the lower corner in spacing units.
    """
    v = np.ascontiguousarray(grid, dtype=np.float64)
    h = np.ascontiguousarray(spacing, dtype=np.float64)
    a = v if interp == 'derived' else np.ascontiguousarray(acc, dtype=np.float64)
    if (v.ndim != 4 or v.shape[-1] != 3 or a.shape != v.shape or h.shape != (3,)
            or not np.isfinite(h).all() or not (h > 0).all()
            or not np.isfinite(v).all() or not np.isfinite(a).all()
            or not (0 < width < 1 and eps > 0 and np.isfinite(eps))):
        raise ValueError('invalid grid, acceleration, spacing or tolerances')
    shape = np.array(v.shape[:3], dtype=np.int32)
    c = np.asarray(cells)
    pad = int(interp != 'bilinear')
    if (c.ndim != 2 or c.shape[1] != 4 or c.dtype.kind not in 'iu'
            or (c[:, :3] < pad).any() or (c[:, :3] >= shape-1-pad).any()
            or (c[:, 3] < 1).any() or (c[:, 3] > 7).any()):
        raise ValueError('invalid face mask or missing stencil')
    c = np.ascontiguousarray(c, dtype=np.int32)
    cap = max(64, len(c))
    stats = np.empty(5)
    while True:
        roots = np.empty((cap, 6))
        n = worker().submit(api(), INTERP.index(interp), SOLVERS.index(solver),
                            len(c), cap, shape, c, h, v, a, roots, stats, eps, width).result()
        if n != -1:
            break
        cap *= 2
    if n < 0 or not np.isfinite(roots[:n]).all():
        raise RuntimeError(f'pvBezier native error {n}')
    return roots[:n].copy(), dict(total_ms=stats[0], solve_ms=stats[1],
                                  faces=int(stats[2]), candidates=int(stats[3]),
                                  zero_faces=int(stats[4]), roots=n)
