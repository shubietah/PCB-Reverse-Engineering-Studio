"""M7: licensed datasets split by board family, held-out detector benchmark, model registry with rollback."""
import json, os, shutil, tempfile, unittest
from pathlib import Path
from pcb_studio import core, training
import sys as _sys; _sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))  # noqa: E702
from _verify import verify, add_verified  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
try:
    import cv2, numpy  # noqa: F401
    HAVE_CV = True
except ImportError:
    HAVE_CV = False


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.d = Path(self.tmp.name)
        os.environ['PCB_STUDIO_MODELS'] = str(self.d / 'models')

    def tearDown(self):
        os.environ.pop('PCB_STUDIO_MODELS', None); self.tmp.cleanup()

    def demo(self, name='demo'):
        f = self.d / name; shutil.copytree(ROOT / 'examples' / 'demo_board', f)
        p = core.load(f); core.set_bbox(p, 'U1', [0.4, 0.4, 0.6, 0.6]); core.save(p, f)
        return f

    def fake_ds(self):
        return {'name': 'x', 'version': 1, 'manifest_sha256': 'abc', 'licences': ['CC0-1.0'], 'shareable': True}


class Datasets(Base):
    def test_split_by_family(self):
        s = training.split_families(['a', 'b', 'c', 'd', 'e'])
        self.assertEqual(s, training.split_families(['e', 'd', 'c', 'b', 'a']))
        self.assertEqual(sorted(s.values()).count('test'), 1); self.assertIn('val', s.values())
        self.assertEqual(set(training.split_families(['only']).values()), {'train'})

    def test_build_from_projects_with_licences(self):
        a, b = self.demo('a'), self.demo('b')
        boards = [{'folder': a, 'licence': 'own-work', 'family': 'demo-A', 'source': 'bench photos'},
                  {'folder': b, 'licence': 'CC-BY-4.0', 'family': 'demo-B', 'source': 'open hardware'}]
        self.assertRaises(ValueError, training.build_dataset, [dict(boards[0], licence='unknown')], self.d / 'x', 'n')
        self.assertRaises(ValueError, training.build_dataset, [dict(boards[0], family='')], self.d / 'x2', 'n')
        ds = training.build_dataset(boards, self.d / 'ds', 'demo-set')
        self.assertFalse(ds['shareable'])  # own-work is private
        self.assertEqual({e['split'] for e in ds['boards']}, {'train', 'test'})
        lab = json.loads((self.d / 'ds' / 'labels' / 'b0001.json').read_text(encoding='utf-8'))
        self.assertEqual([c['ref'] for c in lab['components']], ['U1'])
        self.assertEqual(lab['verified_nets'], core.graph(core.load(a)))
        self.assertEqual(lab['excluded']['parts_without_outline'], 2)
        self.assertGreater(lab['excluded']['visual_records'], 0)
        self.assertEqual(training.coco(ds, ds['boards'][0]['split'])['annotations'][0]['bbox'][2] > 0, True)
        img = next((self.d / 'ds' / 'images').iterdir()); img.write_bytes(img.read_bytes() + b'x')
        self.assertRaises(ValueError, training.load_dataset, self.d / 'ds')

    def test_changed_photo_or_contradiction_refused(self):
        a = self.demo('a'); (a / 'front.png').write_bytes((a / 'front.png').read_bytes() + b'x')
        self.assertRaises(ValueError, training.build_dataset, [{'folder': a, 'licence': 'CC0-1.0', 'family': 'f', 'source': 's'}], self.d / 'y', 'n')
        b = self.demo('b'); p = core.load(b)
        e = next(x for x in p['connections'] if x['state'] == 'electrical')
        third = next(ep for ep in core.endpoints(p) if ep not in (e['a'], e['b']))
        verify(p, core.add_connection(p, e['b'], third, 'visual', 'x'))
        core.add_connection(p, e['a'], third, 'rejected', 'open'); core.save(p, b)
        self.assertRaises(ValueError, training.build_dataset, [{'folder': b, 'licence': 'CC0-1.0', 'family': 'f', 'source': 's'}], self.d / 'z', 'n')

    def test_leakage_detected(self):
        a, b = self.demo('a'), self.demo('b')
        training.build_dataset([{'folder': a, 'licence': 'CC0-1.0', 'family': 'F1', 'source': 's'},
                                {'folder': b, 'licence': 'CC0-1.0', 'family': 'F2', 'source': 's'}], self.d / 'ds', 'n')
        m = json.loads((self.d / 'ds' / 'dataset.json').read_text(encoding='utf-8'))
        m['boards'][1]['family'] = m['boards'][0]['family']
        (self.d / 'ds' / 'dataset.json').write_text(json.dumps(m), encoding='utf-8')
        self.assertRaises(ValueError, training.load_dataset, self.d / 'ds')


@unittest.skipUnless(HAVE_CV, 'OpenCV not installed')
class Tuning(Base):
    def test_tune_register_activate_rollback(self):
        ds = training.synthetic_dataset(self.d / 'syn', {'fa': [1, 2], 'fb': [3], 'fc': [4]})
        r = training.tune_detector(ds, {'diff_threshold': (18, 26), 'fill_min': (0.7,), 'round_max': (0.83,)})
        self.assertEqual(r['test']['split'], 'test'); self.assertEqual(r['grid_size'], 2)
        self.assertRaises(ValueError, training.register, 'detector', 'tuned', r['train'], ds, 'CC0-1.0', params=r['params'])
        m1 = training.register('detector', 'tuned', r['test'], ds, 'CC0-1.0', params=r['params'])
        training.activate('detector', m1)
        self.assertEqual(training.active_detector(), (m1, r['params']))
        worse = dict(r['test'], f1=r['test']['f1'] - 0.1)
        m2 = training.register('detector', 'tuned', worse, ds, 'CC0-1.0', params={'diff_threshold': 40})
        self.assertTrue(m2.endswith('-v2'))
        self.assertRaises(PermissionError, training.activate, 'detector', m2)
        self.assertRaises(ValueError, training.activate, 'detector', m2, True)
        training.activate('detector', m2, True, 'testing a stricter threshold on new boards')
        self.assertEqual(training.active_detector()[1], {'diff_threshold': 40})
        self.assertEqual(training.rollback('detector'), m1)
        self.assertEqual(training.active_detector()[0], m1)
        hist = training.load_registry()['history']
        self.assertEqual([h['action'] for h in hist if h['action'] != 'register'][-3:], ['activate', 'activate', 'rollback'])


class Registry(Base):
    def test_weights_file_kept_verified_not_run(self):
        w = self.d / 'model.onnx'; w.write_bytes(b'not really onnx')
        m = training.register('detector', 'onnx-test', {'split': 'test', 'f1': 0.5}, self.fake_ds(), 'own-work', file=w)
        self.assertEqual(training.get_model(m)['sha256'], core.sha256_file(w))
        self.assertRaises(ValueError, training.activate, 'detector', m)
        f = training.registry_dir() / 'files' / training.get_model(m)['file']; f.write_bytes(b'tampered')
        self.assertRaises(ValueError, training.get_model, m)
        self.assertRaises(ValueError, training.register, 'detector', 'x', {'split': 'test', 'f1': 1}, self.fake_ds(), 'GPL?', params={})
        self.assertEqual(training.active_detector()[0], 'classical-baseline-v1')
        self.assertRaises(ValueError, training.rollback, 'detector')


if __name__ == '__main__':
    unittest.main()
