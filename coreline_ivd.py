"""Extract a display mesh from a verified regular-grid IVD scalar field."""
from functools import lru_cache
from threading import Lock
import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk, vtk_to_numpy


_lock=Lock()


def surface(path, frame, mode, value, *, arrays=True):
    stat=path.stat()
    shape=tuple(reversed(frame['shape_xyz']))
    bounds=tuple(map(tuple,frame['bounds_xyz']))
    with _lock:
        result=_mesh(path,stat.st_size,stat.st_mtime_ns,shape,bounds,mode,value)
    if arrays:
        return result
    return {**result,'surface':{k:a.tolist() for k,a in result['surface'].items()}}


@lru_cache(maxsize=5)
def _mesh(path, size, mtime, shape, bounds, mode, value):
    grid = np.load(path, mmap_mode='r')
    if grid.shape != shape or not np.isfinite(grid).all():
        raise ValueError('Invalid IVD grid')
    if not np.isfinite(value) or value < 0 or mode not in ('percentile', 'absolute'):
        raise ValueError('Invalid threshold')
    if mode == 'percentile' and value > 100:
        raise ValueError('Invalid percentile')
    level = float(np.percentile(grid, value)) if mode == 'percentile' else value
    fraction = np.count_nonzero(grid > level)/grid.size
    bounds = np.array(bounds)
    spacing = np.diff(bounds).ravel() / (np.array(shape[::-1]) - 1)
    stride = max(1, int(np.ceil((grid.size / 2_000_000)**(1/3))))
    while True:
        data = np.ascontiguousarray(grid[::stride, ::stride, ::stride])
        image = vtk.vtkImageData()
        image.SetDimensions(*data.shape[::-1])
        image.SetOrigin(*bounds[:, 0])
        image.SetSpacing(*(spacing * stride))
        image.GetPointData().SetScalars(numpy_to_vtk(data.ravel(), deep=False))
        iso = vtk.vtkFlyingEdges3D()
        iso.SetInputData(image)
        iso.SetValue(0, level)
        iso.ComputeNormalsOff()
        iso.Update()
        mesh = iso.GetOutput()
        if mesh.GetNumberOfPolys() <= 180000:
            break
        stride += 1
    points = vtk_to_numpy(mesh.GetPoints().GetData()).astype(float).round(7)
    faces = vtk_to_numpy(mesh.GetPolys().GetConnectivityArray()).reshape(-1, 3).astype(np.uint32)
    points.flags.writeable=faces.flags.writeable=False
    return dict(surface=dict(points=points, faces=faces), stride=stride,
                setting=dict(mode=mode, value=value, absolute_threshold=level,
                             percentile=value if mode=='percentile' else 100*(1-fraction),
                             positive_fraction=fraction))
