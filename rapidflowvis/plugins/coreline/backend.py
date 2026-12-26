"""FMT editing is optional and lazy. Only edit and ivd write local drafts."""
import shutil
from threading import RLock

from coreline_annotations import Annotations, with_history
from coreline_archive import archived


class Plugin:
    def __init__(self, host):
        self.host = host
        from experiments.Task6_FieldStore import Store, atomic, Conflict
        from experiments.Filter_Task6_CoreLength_1_4 import read_cores
        self.read_cores, self.conflict = read_cores, Conflict
        dataset, local = host.dataset, host.cache
        if dataset == local:
            raise ValueError('标注草稿与数据目录必须分开')
        self.lock = RLock()
        for name in ('current.json','dataset.json','default_split.json','manual_edits.json'):
            source, target = dataset/name, local/name
            if target.exists() and target.read_bytes()!=source.read_bytes():
                raise ValueError('草稿与数据集不匹配，请更换 drafts 目录')
            if not target.exists():
                shutil.copyfile(source, target)
        self.store = with_history(Store)(local)
        self.store.root = dataset
        self.notes = Annotations(self.store,local,host.paths('ivd_history_roots'),atomic)
        self.vtk = host.path('vtk_root',dataset/'preserved_dataset_records')

    def frame(self, key):
        s = self.store
        v = s.preview(key)
        status = s.status()
        return dict(corelines=[line.tolist() for line in v['cores']], cores=len(v['cores']),
                    core_lengths=v['lengths'], ui_core_ids=v['ids'], manual_bridges=v['bridges'],
                    base_cores=len(self.read_cores(s.base_folder(key)/'corelines.vtp')),
                    edit=dict(dirty=key in status['pending_frames'],operations=v['operations'],**status),
                    annotations=self.notes.view(key))

    def handle(self, descriptor, action, body):
        key = body['key']
        frame = self.host.record(key)
        if action=='vtk':
            return archived(self.vtk,frame['flow'],frame['index'],frame['source_frame_velocity_sha256'])
        if action=='trace':
            return self.host.flow.run('pv',body)
        with self.lock:
            if action=='frame':
                return self.frame(key)
            if action=='edit':
                try:
                    return self.store.edit(key,body['operation'],body['revision'])
                except self.conflict as error:
                    raise ValueError(str(error)) from error
            if action=='ivd':
                grid = self.host.find_ivd(frame) if body['action']=='save' else None
                if body['action']=='save' and not grid:
                    raise ValueError('当前 IVD 仅供预览，未通过标注包校验')
                return self.notes.edit_ivd(body,grid)
        raise ValueError('未注册的标注操作')
