"""GUI smoke test. Skipped when Tk or a display is unavailable (CI provides Xvfb on Linux)."""
import os, sys, tempfile, unittest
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
    def test_open_render_export(self):
        from pcb_studio.app import Studio
        from pcb_studio import core
        s = Studio()
        try:
            s.withdraw()
            s.p = core.load(ROOT / 'examples' / 'demo_board'); s.folder = ROOT / 'examples' / 'demo_board'
            s.refresh(); s.update()
            self.assertEqual(len(s.parts.get_children()), len(s.p['parts']))
            self.assertEqual(len(s.net_tree.get_children()), len(s.p['connections']))
            self.assertGreater(s.iw, 0)
            with tempfile.TemporaryDirectory() as d:
                self.assertGreaterEqual(len(core.export(s.p, d)), 1)
        finally:
            s.destroy()

    def test_setup_window_opens(self):
        import tkinter as tk
        from pcb_studio.setup import show_setup
        r = tk.Tk(); r.withdraw()
        try:
            show_setup(r); r.update()
            self.assertTrue(any(isinstance(w, tk.Toplevel) for w in r.winfo_children()))
        finally:
            r.destroy()


if __name__ == '__main__':
    unittest.main()
