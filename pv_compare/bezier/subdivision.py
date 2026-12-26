"""Local octree connectivity for the ambiguous voxel case in §3.
Each cut evaluates the *original* tricubic, never a refitted subcell.
"""
import numpy as np
if __package__:
    from .native import interior
else:
    from native import interior

OCTANTS = np.indices((2,2,2)).reshape(3,-1).T


def subdivide(v, field, roots, swirl, pending, base, q, n, depth, evaluate, hits):
    h = field.spacing.numpy()
    xyz = roots[:,2:5].copy()
    accepted = swirl.copy()
    child_pairs = []
    levels = {}
    count = dict(cut_ms=0., cut_max=0., planes=0, unresolved=0, odd_children=0)
    seg = base
    for level in range(1, depth+1):
        if pending:
            step = 2.**(-level)
            cells = np.array([[*c,7] for c,_,_ in pending], dtype=np.int32)
            cuts = np.array([offset+step for _,offset,_ in pending])
            # Replication matches the project at outer volume boundaries.
            if (cells[:,:3] < 1).any() or (cells[:,:3] >= np.array(v.shape[:3])-2).any():
                padded = np.pad(v, [(1,2)]*3+[(0,0)], mode='edge')
                new, elapsed = interior(padded,h,cells+[1,1,1,0],cuts)
                new[:,2:5] -= h
            else:
                new, elapsed = interior(v,h,cells,cuts)
            count['planes'] += 3*len(pending)
            count['cut_ms'] += elapsed
            # Plane roots outside the current subcell are rejected below.
            ok, residual = evaluate(field, new[:,2:5])
            count['cut_max'] = max(count['cut_max'], residual.max(initial=0.))
            groups = [list(r) for _,_,r in pending]
            for i,row in enumerate(new):
                groups[int(row[0])].append(len(xyz)+i)
            xyz = np.concatenate((xyz,new[:,2:5]))
            accepted = np.r_[accepted,ok]
            todo = []
            for (c,lo,_), ids in zip(pending, groups):
                # A root may lie on two cut faces. Keep it once per child.
                pos = xyz[ids]
                origins = lo+step*OCTANTS
                delta = pos[None]/h-c-origins[:,None]
                mask = ((delta >= -1e-8) & (delta <= step+1e-8)).all(2)
                for child, keep in zip(origins,mask):
                    unique = []
                    for j in np.flatnonzero(keep):
                        if all(np.linalg.norm(pos[j]-xyz[k])>1e-7 for k in unique):
                            unique.append(ids[j])
                    if len(unique) == 2:
                        if accepted[unique].all():
                            child_pairs.append(unique)
                    elif len(unique)>2:
                        todo.append((c, child, unique))
                    elif len(unique)==1:
                        count['odd_children'] += 1
            pending = todo
            if child_pairs:
                seg = np.concatenate((base,xyz[child_pairs]))
        count['unresolved'] = len(pending)
        levels['depth'+str(level)] = hits(seg,q.numpy(),n.numpy())[0]
        count['pending'+str(level)] = len(pending)
    count['final_segments'] = len(seg)
    return seg, levels, count
