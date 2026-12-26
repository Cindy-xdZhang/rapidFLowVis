import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
import unittest

import numpy as np

from coreline_annotations import Annotations, with_history


class Store:
    def __init__(self):
        self.expected = 'sample'
        self.state = {'revision': 0, 'operations': {}}
        self.applied = {}
        self.lock = RLock()

    def record(self, key):
        return {'flow': key.split(':')[0], 'shape_xyz': [4, 3, 2]}

    def edit(self, key, op, revision):
        if revision != self.state['revision']:
            raise ValueError('stale')
        self.state['revision'] += 1


class TestAnnotations(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.grid = self.root / 'ivd.npy'
        np.save(self.grid, np.arange(24).reshape(2,3,4))
        self.editor = with_history(Store)()
        self.key = 'flow:5'

    def annotations(self, roots=()):
        def write(path, data):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data))
        return Annotations(self.editor, self.root, roots, write)

    def test_legacy_read_only(self):
        old = self.root / 'archive'
        old.mkdir()
        path = old / 'draft.json'
        path.write_text(json.dumps({'flows':{'flow':{'keyframes':{'5':{'absolute':1.2}}}},
                                    'history':[{'flow':'flow','index':5,'operation':'set'}]}))
        before = path.read_bytes()
        a = self.annotations([old])
        view = a.view(self.key)
        self.assertEqual(view['legacy'][0]['history'][0]['setting']['absolute'],1.2)
        self.assertIsNone(view['current'])
        self.assertFalse(a.file.exists())
        self.assertEqual(path.read_bytes(),before)

    def test_core_history_rollback(self):
        a = self.annotations()
        self.editor.edit(self.key,dict(kind='delete',first=2),0)
        with self.assertRaises(ValueError):
            self.editor.edit(self.key,dict(kind='reset'),0)
        self.assertEqual(len(a.view(self.key)['core']),1)
        self.assertEqual(a.view('other:5')['core'],[])

    def test_save_undo_and_conflict(self):
        a = self.annotations()
        original = self.grid.read_bytes()
        save = dict(action='save',mode='percentile',value=50,key=self.key,revision=0)
        self.assertEqual(a.edit_ivd(save,self.grid)['current']['absolute_threshold'],11.5)
        with self.assertRaises(ValueError):
            a.edit_ivd(save,self.grid)
        with self.assertRaises(ValueError):
            a.edit_ivd(dict(save,revision=1,value=101),self.grid)
        a.edit_ivd(dict(save,key='flow:6',revision=1,value=75),self.grid)
        a.edit_ivd(dict(save,action='reset',revision=2),None)
        a.edit_ivd(dict(save,action='undo',revision=3),None)
        self.assertEqual(self.annotations().view(self.key)['current']['value'],50)
        a.edit_ivd(dict(save,action='undo',revision=4),None)
        self.assertIsNone(a.view(self.key)['current'])
        self.assertEqual(a.view('flow:6')['current']['value'],75)
        self.assertEqual(self.grid.read_bytes(),original)


if __name__=='__main__':
    unittest.main()
