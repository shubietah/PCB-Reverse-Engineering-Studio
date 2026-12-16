"""GUI smoke tests. Skipped when Tk or a display is unavailable (CI provides Xvfb on Linux)."""
import json, os, shutil, tempfile, unittest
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
        # Collect Tk objects (dialog variables, closures) here on the main thread. Otherwise a later garbage
        # collection may run them on a web-server thread of another test and abort Tcl ("wrong thread").
        import gc; gc.collect()

    def test_save_does_not_silently_replace_changes_made_elsewhere(self):
        from unittest import mock
        from pcb_studio import core
        other = core.load(self.folder); other['notes'] = 'edited in the web UI'; core.save(other, self.folder)
        self.s.p['notes'] = 'edited on the desktop'; self.s.dirty = True
        with mock.patch('pcb_studio.app.messagebox.askyesnocancel', return_value=None) as ask:  # Cancel
            self.assertFalse(self.s.save())
        ask.assert_called_once()
        self.assertEqual(core.load(self.folder)['notes'], 'edited in the web UI')
        with mock.patch('pcb_studio.app.messagebox.askyesnocancel', return_value=True):  # Yes: replace
            self.assertTrue(self.s.save())
        self.assertEqual(core.load(self.folder)['notes'], 'edited on the desktop')
        with mock.patch('pcb_studio.app.messagebox.askyesnocancel') as ask:  # our own last save is not "elsewhere"
            self.assertTrue(self.s.save()); ask.assert_not_called()
        # No: keep the desktop version as a conflict copy and reload what is on disk (nothing is lost)
        other = core.load(self.folder); other['notes'] = 'second web edit'; core.save(other, self.folder)
        self.s.p['notes'] = 'second desktop edit'; self.s.dirty = True
        with mock.patch('pcb_studio.app.messagebox.askyesnocancel', return_value=False), mock.patch('pcb_studio.app.messagebox.showinfo'):
            self.assertFalse(self.s.save())
        self.assertEqual(self.s.p['notes'], 'second web edit')
        copies = list(self.folder.glob('project.conflict-*.json'))
        self.assertEqual(len(copies), 1)
        self.assertEqual(json.loads(copies[0].read_text(encoding='utf-8'))['notes'], 'second desktop edit')

    def test_verification_dialog_enforces_policy_and_retraction_quarantines(self):
        from unittest import mock
        from pcb_studio import core
        e = next(c for c in self.s.p['connections'] if c['state'] == 'visual')
        mid = core.add_measurement(self.s.p, e['a'], e['b'], 'resistance', 0.2, 'Ω', 'synthetic', 'unpowered'); self.s.refresh()
        self.s.change_state(e['id']); w = self.s._last_dialog; v = w._vars
        v['state'].set('electrical'); v['evidence'].set('0.2 ohm unpowered'); v['readings'].selection_set(0)
        with mock.patch('pcb_studio.app.messagebox.askyesno', return_value=True), mock.patch('pcb_studio.app.messagebox.showerror') as err:
            w._commit()  # no reviewer, no path inspection
        err.assert_called_once(); self.assertEqual(core.find_connection(self.s.p, e['id'])['state'], 'visual')
        v['reviewer'].set('GUI tester'); v['inspected'].set(True)
        with mock.patch('pcb_studio.app.messagebox.askyesno', return_value=True):
            w._commit()
        self.s.update()
        self.assertTrue(core.is_verified(core.find_connection(self.s.p, e['id'])))
        self.assertIn(e['a'], {a for n in core.graph(self.s.p).values() for a in n})
        self.s.meas.selection_set(mid)
        with mock.patch.object(self.s, 'askstr', return_value='probe slipped'):
            self.s.retract_measurement()
        self.assertTrue(core.find_connection(self.s.p, e['id'])['quarantine'])
        self.assertIn('quarantined', self.s.net_tree.item(e['id'], 'values')[0])

    def test_open_in_browser_serves_this_project(self):
        from unittest import mock
        import urllib.request
        with mock.patch('pcb_studio.app.messagebox.showinfo'):
            url = self.s.open_web(open_browser=False)
        try:
            base, token = url.split('#token=')
            req = urllib.request.Request(base + 'api/v1/projects/_', headers={'X-PCB-Token': token})
            data = json.loads(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10).read())
            self.assertEqual(data['name'], self.s.p['name'])
        finally:
            proc = self.s.web_proc[0]; self.s.stop_web()
        self.assertIsNotNone(proc.poll())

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

    def test_verify_queue_and_cad_compare(self):
        s = self.s
        self.assertEqual(len(s.queue.get_children()), 3)
        s.queue.selection_set('0'); s.show_queue_item()
        self.assertIn('unpowered', s.queue_text.get('1.0', 'end'))
        s.queue_measure(); s.update()
        self.assertTrue(s._last_dialog.winfo_exists()); s._last_dialog.destroy()
        from tkinter import filedialog
        orig = filedialog.askopenfilename
        filedialog.askopenfilename = lambda **k: str(self.folder / 'demo-cad.net')
        try:
            s.compare_cad(); s.update()
        finally:
            filedialog.askopenfilename = orig
        self.assertEqual(s.p['audit'][-1]['action'], 'compare_cad')
        self.assertIn('false_joins=0', s.p['audit'][-1]['detail'])

    @unittest.skipUnless(__import__('importlib').util.find_spec('cv2'), 'OpenCV not installed')
    def test_visible_copper_candidates_from_routed_board(self):
        from pcb_studio import core, synthetic
        im, t = synthetic.routed_board(2003)
        d = Path(self.tmp.name) / 'routed'; d.mkdir(); im.save(d / 'front.png')
        p = core.new_project('routed'); core.record_image(p, 'front', d, 'front.png', *im.size, 'front.png')
        w, h = im.size
        refs = sorted({k.split(':')[0] for k in t['pins']}, key=lambda r: int(r[1:]))
        for ref in refs:
            body = t['bodies'][int(ref[1:]) - 1]
            pins = sorted([k for k in t['pins'] if k.split(':')[0] == ref], key=lambda k: int(k.split(':')[1]))
            core.add_part(p, ref, 'ic', '', 'front', (body[0] + body[2]) / 2 / w, (body[1] + body[3]) / 2 / h, [k.split(':')[1] for k in pins])
            core.set_bbox(p, ref, [body[0] / w, body[1] / h, body[2] / w, body[3] / h])
            for k in pins:
                core.set_pin_position(p, ref, k.split(':')[1], [t['pins'][k][0] / w, t['pins'][k][1] / h])
        core.save(p, d)
        s = self.s; s.dirty = False; s.open(str(d)); s.update()
        from tkinter import messagebox
        orig = messagebox.askyesno, messagebox.showinfo
        messagebox.askyesno = lambda *a, **k: True; messagebox.showinfo = lambda *a, **k: None
        try:
            s.copper_links()
        finally:
            messagebox.askyesno, messagebox.showinfo = orig
        added = [e for e in s.p['connections'] if e['source'] == 'vision']
        self.assertTrue(added)
        self.assertTrue(all(e['state'] == 'visual' for e in added))
        self.assertEqual(core.graph(s.p), {})  # nothing verified automatically
        truth = {frozenset(x) for g in t['visible_nets'] for x in __import__('itertools').combinations(g, 2)}
        self.assertTrue(all(frozenset((e['a'], e['b'])) in truth for e in added))

    def test_erc_boardview_compare_and_kicad_check(self):
        from pcb_studio import core, boardview, kicad_sch
        from tkinter import filedialog, messagebox
        s = self.s
        s.show_erc(); s.update()
        brd = Path(self.tmp.name) / 'demo.brd'; brd.write_text(boardview.export_brd(s.p)[0], encoding='utf-8')
        seen = []
        orig = filedialog.askopenfilename, messagebox.showinfo, messagebox.showerror
        filedialog.askopenfilename = lambda **k: str(brd)
        messagebox.showinfo = messagebox.showerror = lambda *a, **k: seen.append(a)
        try:
            s.compare_brd()
            self.assertEqual(s.p['audit'][-1]['action'], 'compare_boardview')
            self.assertIn('false_joins=0', s.p['audit'][-1]['detail'])
            if kicad_sch.kicad_cli():
                s.kicad_check()
                self.assertEqual(s.p['audit'][-1]['action'], 'kicad_round_trip')
                self.assertIn('equal', s.p['audit'][-1]['detail']); self.assertNotIn('DIFFERENT', s.p['audit'][-1]['detail'])
        finally:
            filedialog.askopenfilename, messagebox.showinfo, messagebox.showerror = orig

    def test_ai_proposals_review_and_cloud_preview(self):
        from tkinter import filedialog, simpledialog
        from pcb_studio import core
        os.environ['PCB_STUDIO_CLOUD_CONFIG'] = str(Path(self.tmp.name) / 'cloud.json')
        s = self.s
        ans = Path(self.tmp.name) / 'answer.json'
        ans.write_text(json.dumps({'summary': 's', 'candidate_connections': [{'a': 'U1:2', 'b': 'C1:2', 'status': 'verified', 'evidence': 'trace'}],
                                   'components': [{'reference': 'U1', 'candidate_mpn': 'TEST-1'}]}), encoding='utf-8')
        orig = filedialog.askopenfilename, simpledialog.askstring
        filedialog.askopenfilename = lambda **k: str(ans); simpledialog.askstring = lambda *a, **k: 'looks plausible'
        try:
            s.import_review(); s.update()
            self.assertEqual(len(s.ai_tree.get_children()), 2)
            nets = core.graph(s.p)
            for pid in list(s.ai_tree.get_children()):
                s.ai_tree.selection_set(pid); s.decide_ai(True)
            self.assertEqual(len(s.ai_tree.get_children()), 0)
            e = [c for c in s.p['connections'] if c['source'] == 'ai'][0]
            self.assertEqual(e['state'], 'inferred'); self.assertEqual(core.graph(s.p), nets)
            self.assertEqual(s.p['parts']['U1']['identification']['status'], 'candidate')
            s.undo(); s.update(); self.assertEqual(len(s.ai_tree.get_children()), 1)
        finally:
            filedialog.askopenfilename, simpledialog.askstring = orig
        st = s.refresh_models()
        self.assertIn('Ollama', s.local_state.get())
        d = s.cloud_settings(); d['cap'].set('2.5'); d['save']()
        from pcb_studio import cloud
        self.assertEqual(cloud.load_settings()['monthly_cap_usd'], 2.5)
        state = s.ask_cloud(); s.update()
        self.assertIn('claude-opus-5-5', state['pv']['model']); self.assertNotIn(s.p['name'], state['pv']['user'])
        s._last_dialog.destroy()
        os.environ.pop('PCB_STUDIO_CLOUD_CONFIG', None)

    def test_analysis_diagnosis_and_report(self):
        from tkinter import filedialog
        s = self.s
        a = s.run_analysis(); self.assertTrue(a['ok']); self.assertIn('Coverage', s.an_text.get('1.0', 'end'))
        d = s.diagnosis_dialog(); d['symptom'].set('No output'); d['hazard'].set('mains'); s.update()
        n = len(s.p.get('diagnosis', []))
        from tkinter import messagebox
        orig_err = messagebox.showerror; errs = []; messagebox.showerror = lambda *a, **k: errs.append(a)
        try:
            d['ok']()  # refused: hazard not acknowledged
        finally:
            messagebox.showerror = orig_err
        self.assertTrue(errs); self.assertEqual(len(s.p['diagnosis']), n)
        d['ack'].set(True); d['next'].set('Unpowered resistance check'); d['ok'](); s.update()
        self.assertEqual(len(s.diag_tree.get_children()), n + 1)
        s.diag_tree.selection_set(s.diag_tree.get_children()[-1]); s.show_diagnosis()
        self.assertIn('qualified procedures', s.an_text.get('1.0', 'end'))
        out = Path(self.tmp.name) / 'r.md'
        orig = filedialog.asksaveasfilename; filedialog.asksaveasfilename = lambda **k: str(out)
        try:
            s.save_report()
        finally:
            filedialog.asksaveasfilename = orig
        self.assertIn('## Diagnosis log', out.read_text(encoding='utf-8'))

    def test_training_studio_build_and_activate(self):
        from pcb_studio import training, core
        os.environ['PCB_STUDIO_MODELS'] = str(Path(self.tmp.name) / 'models')
        from tkinter import messagebox
        orig = messagebox.showinfo; messagebox.showinfo = lambda *a, **k: None
        try:
            s = self.s; d = s.training_studio(); s.update()
            self.assertIn('builtin', d['tree'].get_children())
            p = core.load(self.folder); core.set_bbox(p, 'U1', [.4, .4, .6, .6]); core.save(p, self.folder)
            other = Path(self.tmp.name) / 'demo2'; shutil.copytree(self.folder, other)
            b = s.dataset_builder(s._last_dialog); b['family'].set('A'); b['source'].set('bench'); b['add'](str(self.folder))
            b['family'].set('B'); b['add'](str(other)); b['build'](str(Path(self.tmp.name) / 'ds'))
            ds = training.load_dataset(Path(self.tmp.name) / 'ds'); self.assertEqual(len(ds['boards']), 2); self.assertFalse(ds['shareable'])
            d['tree'].selection_set('builtin'); d['activate'](); self.assertEqual(training.load_registry()['active']['detector'], 'builtin')
        finally:
            messagebox.showinfo = orig; os.environ.pop('PCB_STUDIO_MODELS', None)

    def test_setup_window_opens(self):
        import tkinter as tk
        from pcb_studio.setup import show_setup
        show_setup(self.s); self.s.update()
        self.assertTrue(any(isinstance(w, tk.Toplevel) for w in self.s.winfo_children()))


if __name__ == '__main__':
    unittest.main()
