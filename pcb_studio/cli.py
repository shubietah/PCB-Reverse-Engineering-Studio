"""Command-line entry point: GUI by default, plus --version and a headless --selftest used by installer checks."""
import argparse, importlib, importlib.util, json, sys, tempfile
from pathlib import Path


def selftest(verbose=True):
    """Exercise the offline core end to end in a temporary folder. Returns 0 on success."""
    from . import __version__, core, resources, kicad_sch, boardview, analysis, ai
    say = print if verbose else (lambda *a: None)
    say(f'PCB Reverse Engineering Studio {__version__} (schema {core.SCHEMA_VERSION}), Python {sys.version.split()[0]}')
    assert 'not an electrical continuity sensor' in ai.RULES, 'engineering protocol missing'
    assert resources.doc('SETUP.md').is_file(), 'bundled docs missing'
    with tempfile.TemporaryDirectory() as d:
        p = core.new_project('selftest')
        core.add_part(p, 'U1', 'regulator', 'X', 'front', .5, .5, ['1', '2', '3'])
        core.add_part(p, 'C1', 'capacitor', '', 'front', .2, .2, ['1', '2'])
        p['image_meta']['front'] = {'sha256': None, 'width': 1000, 'height': 800, 'original_name': '', 'imported': None}
        for ref, pins in (('U1', ('1', '2', '3')), ('C1', ('1', '2'))):
            for i, pin in enumerate(pins):
                core.set_pin_position(p, ref, pin, [0.1 + 0.1 * i, 0.2 if ref == 'U1' else 0.6])
        cid = core.add_connection(p, 'U1:1', 'C1:1', 'visual', 'trace')
        mid = core.add_measurement(p, 'U1:1', 'C1:1', 'resistance', 0.2, 'Ω', 'selftest fixture', 'unpowered', 'selftest')
        try:
            core.set_connection_state(p, cid, 'electrical', 'prose only')
            raise AssertionError('verification without readings or reviewer was accepted')
        except ValueError:
            pass
        core.set_connection_state(p, cid, 'electrical', 'selftest fixture reading', [mid], reviewer='selftest', path_inspected=True)
        core.add_connection(p, 'U1:2', 'C1:2', 'inferred', 'guess', source='ai')
        core.save(p, d); q, rev = core.load_with_revision(d)
        res = core.export(q, Path(d) / 'out', revision=rev)
        files = [n for n in core.EXPORT_FILES if (Path(d) / 'out' / n).is_file()]
        assert len(files) == len(core.EXPORT_FILES), set(core.EXPORT_FILES) - set(files)
        assert res.audit_ok and not core.verify_export(Path(d) / 'out'), core.verify_export(Path(d) / 'out')
        assert core.graph(q) == {'N001': ['C1:1', 'U1:1']}, core.graph(q)
        text, _ = kicad_sch.schematic(q); assert text.count('(label ') == 2
        brd, man = boardview.export_brd(q, 'complete')
        assert boardview.parse_brd(brd, man)['nets'] == {'N001': ['C1:1', 'U1:1']}
        assert analysis.analyse(q)['ok']
        say(f'core, verification gate, exports ({len(files)} files, audit OK), KiCad schematic, boardview, analysis: OK')
        from . import web
        import urllib.request
        srv = web.LocalServer(d); srv.start()
        try:
            base = f'http://127.0.0.1:{srv.port}'
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            assert b'app.js' in opener.open(base + '/', timeout=10).read()
            req = urllib.request.Request(base + '/api/v1/projects/_', headers={'X-PCB-Token': srv.token})
            assert json.loads(opener.open(req, timeout=10).read())['nets'] == {'N001': ['C1:1', 'U1:1']}
        finally:
            srv.stop()
        say('local web UI (loopback, token): OK')
    for mod, what in (('cv2', 'OpenCV (detection, stitching, copper)'), ('pypdf', 'pypdf (datasheet indexing)'),
                      ('anthropic', 'Anthropic SDK (optional cloud AI)'), ('keyring', 'keyring (OS credential store)')):
        if importlib.util.find_spec(mod) is None:
            say(f'{what}: not included'); continue
        try:
            importlib.import_module(mod); say(f'{what}: available')
        except Exception as e:
            say(f'{what}: BROKEN ({e})'); return 1
    try:
        import tkinter
        say(f'Tk {tkinter.TkVersion}: available')
    except Exception as e:  # pragma: no cover
        say(f'Tk: NOT available ({e})'); return 1
    say('SELFTEST PASSED')
    return 0


def main(argv=None):
    from . import __version__
    ap = argparse.ArgumentParser(prog='pcb-studio', description='PCB Reverse Engineering Studio')
    ap.add_argument('--version', action='store_true', help='print the version and exit')
    ap.add_argument('--selftest', action='store_true', help='run the headless self-test and exit')
    ap.add_argument('--gui-smoke', type=float, metavar='SECONDS', help='open the main window, close it after SECONDS (installer check)')
    ap.add_argument('--web', action='store_true', help='serve the local-only web UI for FOLDER (a project or a folder of projects) instead of the desktop window')
    ap.add_argument('--port', type=int, default=0, help='web UI port (default: a free port)')
    ap.add_argument('--no-browser', action='store_true', help='with --web: print the link instead of opening a browser')
    ap.add_argument('project', nargs='?', help='project folder to open (with --web: project or workspace folder, default: current folder)')
    a = ap.parse_args(argv)
    if a.version:
        print(__version__); return 0
    if a.selftest:
        try:
            return selftest()
        except Exception as e:
            print(f'SELFTEST FAILED: {e!r}'); return 1
    if a.web:
        from . import web
        try:
            return web.serve(a.project or '.', port=a.port, open_browser=not a.no_browser)
        except (ValueError, OSError) as e:
            print(f'Web UI not started: {e}'); return 2
    from .app import Studio
    s = Studio()
    if a.project:
        s.after(100, lambda: s.open(a.project))
    if a.gui_smoke:
        def close():
            print(json.dumps({'gui': 'ok', 'title': s.title(), 'tabs': len(s.winfo_children())})); s.dirty = False; s.destroy()
        s.after(int(a.gui_smoke * 1000), close)
    s.mainloop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
