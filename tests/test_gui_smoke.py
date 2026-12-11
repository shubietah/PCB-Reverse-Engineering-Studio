"""GUI smoke tests. Skipped when Tk or a display is unavailable (CI provides Xvfb on Linux)."""
import os, shutil, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
try:
    import tkinter
    root = tkinter.Tk(); root.destroy(); HAVE_TK = True
except Exception:  # no Tk or no display
    HAVE_TK = False
    if os.environ.get('PCB_STUDIO_REQUIRE_GUI') == '1':
        raise


@unittest.skipUnless(HAVE_TK, 'Tk display not available')
class GuiSmoke(unittest.TestCase):
    def setUp(self):
        from pcb_studio.app import Studio
        self.tmp = tempfile.TemporaryDirectory()
        os.environ['PCB_STUDIO_KB'] = str(Path(self.tmp.name) / 'kb.sqlite')
        self.folder = Path(self.tmp.name) / 'demo'
        shutil.copytree(ROOT / 'examples' / 'demo_board', self.folder)
        self.s = Studio(); self.s.geometry('1200x800'); self.s.update()
        self.s.open(str(self.folder)); self.s.update()

    def tearDown(self):
        if self.s.kb: self.s.kb.close()
        self.s.dirty = False; self.s.destroy(); self.tmp.cleanup()
        os.environ.pop('PCB_STUDIO_KB', None)

    def overlay_texts(self):
        c = self.s.canvas
        return [c.itemcget(i, 'text') for i in c.find_withtag('overlay') if c.type(i) == 'text']

    def test_open_render_export(self):
        s = self.s
        self.assertEqual(len(s.parts.get_children()), 3)
        self.assertEqual(len(s.net_tree.get_children()), 4)
        self.assertEqual(len(s.lm_tree.get_children()), 5)
        self.assertGreater(s.iw, 0)
        self.assertIn('U1', self.overlay_texts())
        self.assertIn('Registration (similarity, 5 pairs, mirrored)', s.reg_text.get())
        from pcb_studio import core
        with tempfile.TemporaryDirectory() as d:
            self.assertGreaterEqual(len(core.export(s.p, d)), 1)

    def test_back_side_shows_registered_front_parts(self):
        s = self.s; s.side.set('back'); s.side_changed(); s.update()
        self.assertIn('U1 (other side)', self.overlay_texts())
        s.ghost.set(False); s.draw_overlay()
        self.assertNotIn('U1 (other side)', self.overlay_texts())

    def test_view_transform_round_trip_and_undo(self):
        s = self.s; s.side.set('back'); s.rotate(90); s.toggle_mirror(); s.scale(2.0); s.update()
        pos = [0.31, 0.72]
        cx, cy = s.to_canvas('back', pos)
        back = s.from_canvas(cx, cy)
        self.assertAlmostEqual(back[0], pos[0], places=9); self.assertAlmostEqual(back[1], pos[1], places=9)
        self.assertIsNotNone(s.photo)
        s.parts.selection_set('U1'); s.update()
        s.mutate('move U1', __import__('pcb_studio.core', fromlist=['x']).move_part, 'U1', 0.7, 0.5)
        self.assertEqual(s.p['parts']['U1']['x'], 0.7)
        s.undo(); self.assertNotEqual(s.p['parts']['U1']['x'], 0.7)
        s.redo(); self.assertEqual(s.p['parts']['U1']['x'], 0.7)

    def test_library_lookup_sets_candidate_only(self):
        s = self.s
        s.get_kb().import_pack(ROOT / 'examples' / 'knowledge' / 'example-pack.json')
        s.parts.selection_set('U1'); s.update()
        s.lib_mark.set('L33'); s.lib_pkg.set('SOT-23'); s.kb_lookup()
        self.assertEqual(s.p['parts']['U1']['package'], 'SOT-23')
        self.assertEqual(s.lib_tree.item('0', 'text'), 'EXAMPLE-LDO100-33')
        s.lib_tree.selection_set('0'); s.kb_set_candidate()
        ident = s.p['parts']['U1']['identification']
        self.assertEqual((ident['mpn'], ident['status'], ident['source']), ('EXAMPLE-LDO100-33', 'candidate', 'knowledgebase'))
        self.assertIn('EXAMPLE-LDO100-33', s.kb_references())
        self.assertEqual(len(s.p['connections']), 4)

    def test_detect_and_accept_proposal(self):
        s = self.s
        s.detect_components(); s.update()
        self.assertGreaterEqual(len(s.proposals), 1)
        answers = iter(['Q9', 'unknown', '1,2,3'])
        s.askstr = lambda *a, **k: next(answers)
        s.prop_list.selection_set(0); s.accept_proposal()
        self.assertIn('Q9', s.p['parts'])
        self.assertIsNotNone(s.p['parts']['Q9']['bbox'])
        self.assertIn('classical-baseline', s.p['audit'][-1]['detail'])

    def test_setup_window_opens(self):
        import tkinter as tk
        from pcb_studio.setup import show_setup
        show_setup(self.s); self.s.update()
        self.assertTrue(any(isinstance(w, tk.Toplevel) for w in self.s.winfo_children()))


if __name__ == '__main__':
    unittest.main()
