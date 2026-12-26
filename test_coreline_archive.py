"""Small VTP fixture for the optional Task6 extraction archive."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import vtk

from coreline_archive import archived


class TestArchive(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(archived.cache_clear)
        self.root = Path(temp.name)
        folder = self.root / 'flow' / 'frame_007'
        folder.mkdir(parents=True)
        points, lines = vtk.vtkPoints(), vtk.vtkCellArray()
        for y, xs in enumerate(([0, 1], [0, 1, 2], [0, 2, 4], [0, 3, 6])):
            lines.InsertNextCell(len(xs))
            for x in xs:
                lines.InsertCellPoint(points.InsertNextPoint(x, y, 0))
        poly = vtk.vtkPolyData()
        poly.SetPoints(points)
        poly.SetLines(lines)
        writer = vtk.vtkXMLPolyDataWriter()
        writer.SetFileName(str(folder / 'vtk_stripped.vtp'))
        writer.SetInputData(poly)
        self.assertEqual(writer.Write(), 1)
        records = {
            'prepared_input.json': {'files': {'relative_velocity.npy': 'expected'}},
            'extraction.json': dict(h=1, stripped_lines=4, selected_lines=3, merged_lines=2,
                                    minimum_vertices=3, selected_raw_ids=[1, 2, 3],
                                    sources=[[{'source': 0}], [{'source': 1}, {'source': 2}]],
                                    lengths=[2, 11]),
            # Edited archives only contain the post-edit lengths here.
            'length_filter.json': dict(minimum_length=5, minimum_length_h=5, lengths=[9]),
        }
        for name, record in records.items():
            (folder / name).write_text(json.dumps(record), encoding='utf8')
        files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}
        (folder / 'completed.json').write_text(json.dumps({'files': files}), encoding='utf8')
        self.folder = folder

    def test_original_stages_after_manual_edits(self):
        result = archived(self.root, 'flow', 7, 'expected')
        self.assertEqual(result['counts'], [4, 3, 2, 1])
        self.assertEqual([m['stage'] for m in result['meta']], ['short', 'length', 'kept', 'kept'])
        self.assertEqual(result['meta'][2]['mergedLength'], 11)
        self.assertEqual(result['meta'][2]['length'], 4)

    def test_wrong_field_or_modified_file(self):
        with self.assertRaisesRegex(ValueError, '速度场'):
            archived(self.root, 'flow', 7, 'different')
        (self.folder / 'extraction.json').write_text('{}', encoding='utf8')
        with self.assertRaisesRegex(ValueError, '校验失败'):
            archived(self.root, 'flow', 7, 'expected')


if __name__ == '__main__':
    unittest.main()
