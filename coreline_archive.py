"""Read the frozen VTK extraction before vertex, merge and length filtering."""
from functools import lru_cache
import hashlib
import json

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def read_lines(path):
    reader = vtk.vtkXMLPolyDataReader()
    reader.SetFileName(str(path))
    reader.Update()
    poly = reader.GetOutput()
    if reader.GetErrorCode():
        raise ValueError('VTK 原始核线文件读取失败')
    if not poly.GetNumberOfPoints():
        return []
    pts = vtk_to_numpy(poly.GetPoints().GetData()).astype(float)
    cells = poly.GetLines()
    offsets = vtk_to_numpy(cells.GetOffsetsArray())
    ids = vtk_to_numpy(cells.GetConnectivityArray())
    return [pts[ids[a:b]] for a,b in zip(offsets, offsets[1:])]


@lru_cache(maxsize=8)
def archived(root, flow, index, expected):
    folder = root/flow/f'frame_{index:03d}'
    if not (folder/'completed.json').is_file():
        raise ValueError('当前帧缺少 VTK 提取档案，请检查 vtk_root')
    files = read_json(folder/'completed.json')['files']
    for name in ['prepared_input.json', 'vtk_stripped.vtp', 'extraction.json', 'length_filter.json']:
        if hashlib.sha256((folder/name).read_bytes()).hexdigest()!=files[name]:
            raise ValueError('VTK 提取档案校验失败')
    if read_json(folder/'prepared_input.json')['files']['relative_velocity.npy'] != expected:
        raise ValueError('VTK 输入速度场与标注清单版本不一致')
    extraction = read_json(folder/'extraction.json')
    lengths = read_json(folder/'length_filter.json')
    curves = read_lines(folder/'vtk_stripped.vtp')
    if len(curves)!=extraction['stripped_lines']:
        raise ValueError('VTK 折线数量不符')
    h = extraction['h']
    # Manual revisions replace length_filter.lengths with edited lengths.
    # The extraction record still indexes the original merged VTK polylines.
    merged_lengths = extraction['lengths']
    retained = set(lengths.get('retained_merged_ids',
                  [i for i,d in enumerate(merged_lengths) if d>=lengths['minimum_length']]))
    metadata = [dict(vertices=len(c),length=float(np.linalg.norm(np.diff(c,axis=0),axis=1).sum()/h),
                     stage='short') for c in curves]
    for merged, members in enumerate(extraction['sources']):
        for member in members:
            raw = extraction['selected_raw_ids'][member['source']]
            metadata[raw].update(merged=merged, mergedLength=merged_lengths[merged]/h,
                                 stage='kept' if merged in retained else 'length')
    return dict(lines=[c.tolist() for c in curves],meta=metadata,
                counts=[len(curves),extraction['selected_lines'],extraction['merged_lines'],len(retained)],
                vertices=extraction['minimum_vertices'],minimum=lengths['minimum_length_h'])
