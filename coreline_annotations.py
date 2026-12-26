"""Local-only annotation history. Never writes to the package or legacy IVD stores."""
from datetime import datetime, timezone
import json
import math
from threading import RLock


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def summary(op):
    out = {k: op[k] for k in ('kind', 'first', 'second') if k in op}
    if 'points' in op:
        out['vertices'] = len(op['points'])
    return out


def with_history(store):
    class LocalStore(store):
        def edit(self, key, operation, revision):
            # Store.edit copies state before validating, then commits it atomically.
            # Include the audit entry in that same commit, even on undo/reset.
            with self.lock:
                previous = self.state
                event = dict(key=key, at=timestamp(), revision=previous['revision']+1,
                             operation=summary(operation))
                active = previous['operations'].get(key, [])
                if operation['kind']=='undo' and active:
                    event['undone'] = summary(active[-1])
                if operation['kind']=='reset':
                    event['removed'] = len(active)
                self.state = dict(previous, local_history=[*previous.get('local_history', []), event])
                try:
                    return super().edit(key, operation, revision)
                except Exception:
                    self.state = previous
                    raise
    return LocalStore


def historical_ivd(roots):
    """Keep original time indices and foreign grids separate from Task6 settings."""
    sources = {}
    for root in roots:
        path = root/'draft.json'
        if not path.is_file():
            continue
        doc = json.loads(path.read_text(encoding='utf-8-sig'))
        for flow, params in doc['flows'].items():
            entries = []
            history = doc.get('history', [])
            for n, event in enumerate(history):
                if event['flow'] != flow:
                    continue
                index = str(event.get('index'))
                following = history[n+1]['previous'] if n+1 < len(history) else doc['flows']
                anchor = following[flow]['keyframes'].get(index)
                entries.append(dict(index=event.get('index'), kind=event['operation'],
                                    at=event.get('at'), setting=anchor))
            sources.setdefault(flow, []).append(dict(name=root.name, history=entries,
                                                      keyframes=params.get('keyframes', {})))
    return sources


class Annotations:
    def __init__(self, editor, local, roots, atomic):
        self.editor = editor
        self.file = local/'annotations'/'ivd'/'draft.json'
        self.atomic = atomic
        self.lock = RLock()
        self.sources = historical_ivd(roots)
        self.state = (json.loads(self.file.read_text(encoding='utf-8-sig')) if self.file.exists()
                      else dict(dataset=editor.expected, revision=0, overrides={}, history=[]))
        if self.state['dataset'] != editor.expected:
            raise ValueError('IVD 草稿对应另一数据集，请更换 drafts 目录')

    def view(self, key):
        with self.lock, self.editor.lock:
            flow = self.editor.record(key)['flow']
            def matches(event):
                return event['key'].partition(':')[0] == flow
            return dict(
                key=key, revision=self.state['revision'], current=self.state['overrides'].get(key),
                applied={k:[summary(op) for op in ops] for k,ops in self.editor.applied.items()
                         if k.partition(':')[0] == flow and ops},
                core=[e for e in self.editor.state.get('local_history', []) if matches(e)],
                ivd=[e for e in self.state['history'] if matches(e)],
                legacy=self.sources.get(flow, []))

    def edit_ivd(self, body, grid):
        key = body['key']
        frame = self.editor.record(key)
        with self.lock:
            if body['revision'] != self.state['revision']:
                raise ValueError('IVD 草稿已变化，请刷新后重试')
            current = self.state['overrides'].get(key)
            action = body['action']
            if action == 'save':
                mode = body['mode']
                value = float(body['value'])
                if (not grid or not math.isfinite(value) or value < 0
                        or mode not in ('percentile','absolute') or mode=='percentile' and value>100):
                    raise ValueError('缺少匹配的 IVD 网格或阈值无效')
                import numpy as np
                data = np.load(grid,mmap_mode='r')
                if data.shape != tuple(reversed(frame['shape_xyz'])) or not np.isfinite(data).all():
                    raise ValueError('IVD 网格无效')
                level = float(np.percentile(data,value)) if mode=='percentile' else value
                updated = dict(mode=mode,value=value,absolute_threshold=level)
            elif action=='reset':
                updated = None
            elif action=='undo':
                # Each undo removes the last still-effective operation in this frame.
                stack = []
                for e in self.state['history']:
                    if e['key']==key:
                        if e['action']=='undo':
                            stack.pop()
                        else:
                            stack.append(e)
                if not stack:
                    raise ValueError('本帧没有可撤销的 IVD 操作')
                updated = stack[-1]['before']
            else:
                raise ValueError('无效的 IVD 标注操作')
            if updated==current and action!='undo':
                raise ValueError('标注值未改变')
            rev = self.state['revision']+1
            event = dict(key=key,revision=rev,at=timestamp(),action=action,before=current,after=updated)
            overrides = self.state['overrides'].copy()
            if updated is None:
                overrides.pop(key,None)
            else:
                overrides[key] = updated
            next_state = dict(self.state, overrides=overrides, revision=rev,
                              history=[*self.state['history'], event])
            self.atomic(self.file, next_state)
            self.state = next_state
            return self.view(key)
