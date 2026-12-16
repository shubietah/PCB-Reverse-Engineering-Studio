import json, tempfile, unittest
from pathlib import Path
from PIL import Image
from pcb_studio import core
import sys as _sys; _sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))  # noqa: E702
from _verify import verify, add_verified  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.p = core.new_project('Schema')
        for r in ['R1', 'U1', 'C1']:
            core.add_part(self.p, r, 'unknown', '', 'front', .2, .3, ['1', '2'])

    def test_v1_project_migrates_and_round_trips(self):
        p = core.validate(json.loads((ROOT / 'tests' / 'fixtures' / 'v1_project.json').read_text(encoding='utf-8')))
        self.assertEqual(p['version'], core.SCHEMA_VERSION)
        self.assertTrue(all(e['source'] == 'manual' and e['id'] for e in p['connections']))
        self.assertEqual([a['detail'] for a in p['audit'] if a['action'] == 'migrate'], ['schema 1 -> 2', 'schema 2 -> 3', 'schema 3 -> 4', 'schema 4 -> 5', 'schema 5 -> 6', 'schema 6 -> 7',
                          'schema 7 -> 8 (verified links without a structured verification record will be quarantined for re-verification)'])
        self.assertEqual(p['view']['back'], {'rotation': 0, 'mirror': False})
        with tempfile.TemporaryDirectory() as d:
            core.save(p, d)
            self.assertEqual(core.load(d), p)

    def test_unknown_version_rejected(self):
        bad = core.new_project(); bad['version'] = 99
        self.assertRaises(ValueError, core.validate, bad)

    def test_ai_cannot_create_verified(self):
        self.assertRaises(ValueError, core.add_connection, self.p, 'R1:1', 'U1:1', 'electrical', 'AI says so', 'ai')
        cid = core.add_connection(self.p, 'R1:1', 'U1:1', 'visual', 'AI proposal', 'ai')
        self.assertEqual(core.graph(self.p), {})
        # A human may promote it explicitly with evidence; this is recorded.
        self.assertRaises(ValueError, core.set_connection_state, self.p, cid, 'electrical', ' ')
        verify(self.p, cid)
        self.assertEqual(len(core.graph(self.p)), 1)
        e = core.find_connection(self.p, cid)
        self.assertEqual(e['history'][0]['from'], 'visual')
        self.assertEqual(core.validate(self.p)['connections'][0]['state'], 'electrical')

    def test_tampered_ai_verified_rejected_on_load(self):
        cid = core.add_connection(self.p, 'R1:1', 'U1:1', 'inferred', 'AI', 'ai')
        core.find_connection(self.p, cid)['state'] = 'electrical'
        self.assertRaises(ValueError, core.validate, self.p)

    def test_unknown_state_is_kept_separate(self):
        core.add_connection(self.p, 'R1:1', 'U1:1', 'unknown', 'reading unstable, board not discharged')
        add_verified(self.p, 'R1:2', 'U1:2')
        r = core.connectivity_report(self.p)
        self.assertEqual(len(r['verified_nets']), 1)
        self.assertEqual(len(r['candidates_and_unknowns']['unknown']), 1)
        self.assertIn('R1:1', r['unresolved_endpoints'])
        self.assertNotIn('R1:2', r['unresolved_endpoints'])

    def test_delete_part_and_connection_audited(self):
        cid = core.add_connection(self.p, 'R1:1', 'U1:1', 'visual', 'trace')
        core.add_connection(self.p, 'C1:1', 'U1:2', 'visual', 'trace')
        core.delete_connection(self.p, cid)
        core.delete_part(self.p, 'C1')
        self.assertEqual(self.p['connections'], [])
        actions = [a['action'] for a in self.p['audit']]
        self.assertIn('delete_connection', actions)
        self.assertIn('delete_part', actions)

    def test_image_hash_detects_change(self):
        with tempfile.TemporaryDirectory() as d:
            Image.new('RGB', (40, 30), 'green').save(Path(d) / 'front-x.png')
            core.record_image(self.p, 'front', d, 'front-x.png', 40, 30, '/tmp/original.jpg')
            self.assertEqual(core.verify_images(self.p, d), [])
            Image.new('RGB', (40, 30), 'red').save(Path(d) / 'front-x.png')
            self.assertIn('SHA-256', core.verify_images(self.p, d)[0])
            self.assertRaises(ValueError, core.record_image, self.p, 'front', d, '../x.png', 1, 1)

    def test_unsafe_image_path_rejected(self):
        self.p['images']['front'] = '../../etc/passwd'
        self.assertRaises(ValueError, core.validate, self.p)

    def test_export_refuses_overwrite_and_reports_classes(self):
        add_verified(self.p, 'R1:1', 'U1:1')
        core.add_connection(self.p, 'R1:2', 'C1:1', 'inferred', 'topology guess')
        with tempfile.TemporaryDirectory() as d:
            core.export(self.p, d)
            self.assertRaises(FileExistsError, core.export, self.p, d)
            core.export(self.p, d, overwrite=True)
            rep = json.loads((Path(d) / 'connectivity-report.json').read_text(encoding='utf-8'))
            self.assertEqual(len(rep['candidates_and_unknowns']['inferred']), 1)
            self.assertEqual(list(Path(d).glob('*.tmp')), [])

    def test_csv_formula_neutralised(self):
        core.add_connection(self.p, 'R1:1', 'U1:1', 'visual', '=HYPERLINK("x")')
        with tempfile.TemporaryDirectory() as d:
            core.export(self.p, d)
            self.assertIn("'=HYPERLINK", (Path(d) / 'connections.csv').read_text(encoding='utf-8-sig'))


if __name__ == '__main__':
    unittest.main()
