"""M1: registration accuracy on the synthetic two-sided board, calibration, editing and undo/redo."""
import json, random, shutil, tempfile, unittest
from pathlib import Path
from PIL import Image
from pcb_studio import core
from pcb_studio.history import History

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / 'examples' / 'demo_board'


class RegistrationAccuracy(unittest.TestCase):
    """Quantified alignment error against a known ground-truth transform (synthetic data)."""

    def setUp(self):
        self.gt = json.loads((DEMO / 'ground_truth.json').read_text(encoding='utf-8'))
        self.p = core.load(DEMO)

    def test_demo_project_and_images_are_consistent(self):
        self.assertEqual(core.verify_images(self.p, DEMO), [])
        for side in core.SIDES:
            with Image.open(DEMO / self.p['images'][side]) as im:
                self.assertEqual(list(im.size), [self.p['image_meta'][side][k] for k in ('width', 'height')])
        self.assertTrue(self.p['registration']['mirrored'])

    def test_click_noise_prediction_error(self):
        rnd = random.Random(11)
        p = core.new_project('noise'); p['image_meta'] = json.loads(json.dumps(self.p['image_meta']))
        f = self.gt['features']; noise_px = 1.5
        def jitter(side, pos):
            w, h = core.image_size(p, side)
            return [pos[0] + rnd.uniform(-noise_px, noise_px) / w, pos[1] + rnd.uniform(-noise_px, noise_px) / h]
        for k in ('hole1', 'hole2', 'hole3', 'hole4', 'via1'):
            core.add_landmark(p, k, jitter('front', f[k]['front']), jitter('back', f[k]['back']))
        reg = core.compute_registration(p, 'similarity')
        self.assertTrue(reg['mirrored'])
        self.assertAlmostEqual(reg['scale'], 20 / 18, delta=0.005)
        self.assertAlmostEqual(reg['rotation_deg'], 4.0, delta=0.3)
        self.assertIsNotNone(reg['loo_rms_px'])
        # Held-out vias, never used as landmarks: true position vs. projected position.
        errs = []
        for k in ('via2', 'via3', 'via4', 'via5'):
            pred = core.to_px(p, 'front', core.map_point(p, 'back', 'front', f[k]['back']))
            true = core.to_px(p, 'front', f[k]['front'])
            errs.append(((pred[0] - true[0]) ** 2 + (pred[1] - true[1]) ** 2) ** .5)
        self.assertLess(max(errs), 3.0, errs)  # < 0.15 mm at 20 px/mm

    def test_round_trip_and_calibration(self):
        pt = [0.3, 0.6]
        back = core.map_point(self.p, 'front', 'back', pt)
        again = core.map_point(self.p, 'back', 'front', back)
        self.assertAlmostEqual(again[0], pt[0], places=9); self.assertAlmostEqual(again[1], pt[1], places=9)
        self.assertAlmostEqual(core.mm_per_px(self.p, 'front'), 0.05, places=9)
        self.assertAlmostEqual(core.mm_per_px(self.p, 'back'), 1 / 18, places=6)  # derived through registration
        self.assertRaises(ValueError, core.set_calibration, self.p, 'front', [0.1, 0.1], [0.1001, 0.1], 5)

    def test_affine_needs_three_and_invalidation(self):
        p = json.loads(json.dumps(self.p))
        core.set_landmark(p, p['landmarks'][0]['id'], 'back', [0.5, 0.5])
        self.assertIsNone(p['registration'])
        reg = core.compute_registration(p, 'affine')
        self.assertGreater(reg['max_px'], 10)  # a misplaced landmark shows up as a large residual
        worst = max(reg['residuals'], key=reg['residuals'].get)
        self.assertEqual(worst, p['landmarks'][0]['id'])

    def test_image_replacement_clears_side_alignment(self):
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(DEMO / 'front.png', Path(d) / 'front-new.png')
            core.record_image(self.p, 'front', d, 'front-new.png', 1320, 840, 'x.png')
        self.assertIsNone(self.p['registration'])
        self.assertNotIn('front', self.p['calibration'])
        self.assertTrue(all(lm['front'] is None and lm['back'] for lm in self.p['landmarks']))


class EditingAndUndo(unittest.TestCase):
    def setUp(self):
        self.p = core.new_project('edit')
        for r in ['R1', 'U1']:
            core.add_part(self.p, r, 'unknown', '', 'front', .2, .3, ['1', '2'])
        self.cid = core.add_connection(self.p, 'R1:1', 'U1:1', 'visual', 'trace')
        core.add_measurement(self.p, 'R1:2', 'U1:2', 'resistance', 10, 'ohm', 'unpowered')

    def test_rename_updates_records(self):
        self.assertEqual(core.edit_part(self.p, 'R1', new_ref='r5', mark='103'), 'R5')
        self.assertEqual(core.find_connection(self.p, self.cid)['a'], 'R5:1')
        self.assertEqual(self.p['measurements'][0]['a'], 'R5:2')
        self.assertEqual(self.p['parts']['R5']['mark'], '103')
        self.assertRaises(ValueError, core.edit_part, self.p, 'R5', new_ref='U1')
        core.validate(self.p)

    def test_pin_edit_guarded(self):
        self.assertRaises(ValueError, core.edit_part, self.p, 'R1', pins=['2', '3'])  # pin 1 in use
        core.edit_part(self.p, 'R1', pins=['1', '2', '3'])
        self.assertEqual(list(self.p['parts']['R1']['pins']), ['1', '2', '3'])
        core.set_pin_position(self.p, 'R1', '3', [0.4, 0.5])
        self.assertRaises(ValueError, core.set_pin_position, self.p, 'R1', '3', [1.4, 0.5])
        core.move_part(self.p, 'R1', 0.9, 0.1)
        self.assertEqual((self.p['parts']['R1']['x'], self.p['parts']['R1']['y']), (0.9, 0.1))

    def test_undo_redo_keeps_audit(self):
        h = History()
        h.checkpoint(self.p, 'delete R1'); core.delete_part(self.p, 'R1')
        n_audit = len(self.p['audit'])
        self.p, label = h.undo(self.p)
        self.assertEqual(label, 'delete R1'); self.assertIn('R1', self.p['parts'])
        self.assertEqual(len(self.p['audit']), n_audit + 1); self.assertEqual(self.p['audit'][-1]['action'], 'undo')
        self.assertIn('delete_part', [a['action'] for a in self.p['audit']])  # the undone action stays on record
        self.p, _ = h.redo(self.p)
        self.assertNotIn('R1', self.p['parts'])
        self.p, _ = h.undo(self.p); h.checkpoint(self.p, 'other')
        self.assertFalse(h.can_redo())

    def test_history_limit(self):
        h = History(limit=3)
        for i in range(5):
            h.checkpoint(self.p, str(i))
        self.assertEqual([x[0] for x in h.undo_stack], ['2', '3', '4'])


if __name__ == '__main__':
    unittest.main()
