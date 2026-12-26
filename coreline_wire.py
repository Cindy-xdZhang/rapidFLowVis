"""Local binary responses. JSON remains available to older API clients.

The first 4 bytes give the padded metadata length in little-endian bytes.
Arrays follow at an 8-byte aligned offset, without decimal conversion.
"""
import json
import struct
import numpy as np

MIME = 'application/x-coreline-arrays'


def read_xyz(body):
    """Three consecutive little-endian float64 columns from the displayed mesh."""
    if not body or len(body)%24 or len(body)>200000*24:
        raise ValueError('无效的采样坐标长度')
    return np.frombuffer(body,dtype='<f8').reshape(3,-1).T


def packet(meta, *arrays):
    header=json.dumps(meta,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
    header+=b' '*((-(4+len(header)))%8)
    return b''.join((struct.pack('<I',len(header)),header,*(a.tobytes() for a in arrays)))


def pack_curves(data):
    lines=data['lines']
    offsets=np.empty(len(lines)+1,dtype='<u4')
    offsets[0]=0
    np.cumsum([len(line) for line in lines],out=offsets[1:])
    # float64 preserves the RK solution, including the physical pathline times.
    meta={k:v for k,v in data.items() if k!='lines'}
    meta.update(layout='lines',count=len(lines))
    if len(offsets)%2:
        offsets=np.append(offsets,np.uint32(0))
    return packet(meta,offsets,np.concatenate(lines).astype('<f8',copy=False))


def pack_surface(data):
    mesh=data['surface']
    points,faces=mesh['points'],mesh['faces']
    meta={k:v for k,v in data.items() if k!='surface'}
    meta.update(layout='surface',vertices=len(points),triangles=len(faces))
    return packet(meta,np.asarray(points,dtype='<f8').T,np.asarray(faces,dtype='<u4').T)


def pack_vectors(data):
    return packet(dict(layout='vectors'),np.asarray(data['vectors'],dtype='<f8'))
