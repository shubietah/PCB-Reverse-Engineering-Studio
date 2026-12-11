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
        self.folder = Path(self.tmp.name) / 'demo'
        shutil.copytree(ROOT / 'examples' / 'demo_board', self.folder)
        self.s = Studio(); self.s.geometry('1200x800'); self.s.update()
        self.s.open(str(self.folder)); self.s.update()

    def tearDown(self):
        self.s.dirty = False; self.s.destroy(); self.tmp.cleanup()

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

    def test_setup_window_opens(self):
        import tkinter as tk
        from pcb_studio.setup import show_setup
        show_setup(self.s); self.s.update()
        self.assertTrue(any(isinstance(w, tk.Toplevel) for w in self.s.winfo_children()))


if __name__ == '__main__':
    unittest.main()
