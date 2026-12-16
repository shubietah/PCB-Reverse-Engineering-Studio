"""v0.12 engineering-integrity regression tests: one or more per confirmed finding (see docs/INDEPENDENT_AUDIT.md).

F01 verification gate · F02 boardview geometry and pin identity · F03 evidence history · F04 cloud consent ·
F05 cross-process saves · F06 spending ledger · F07 export bundle and export audit.
All fixtures are synthetic; nothing here measures real-board accuracy.
"""
import json, math, multiprocessing, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pcb_studio import core, verification, boardview, cloud, export_audit, kicad_sch, locking  # noqa: E402

CTX = multiprocessing.get_context('spawn')  # same behaviour on Windows and Linux


def board(pins_u=('A1', 'B2', '7', 'GND')):
    p = core.new_project('integrity')
    p['image_meta']['front'] = {'sha256': None, 'width': 2000, 'height': 1000, 'original_name': '', 'imported': None}
    core.add_part(p, 'U1', 'ic', '', 'front', .5, .5, list(pins_u))
    core.add_part(p, 'R1', 'resistor', '', 'front', .2, .2, ['1', '2'])
    core.add_part(p, 'C1', 'capacitor', '', 'front', .8, .2, ['1', '2'])
    return p


def reading(p, a, b, value=0.1, unit='Ω', mode='resistance', power='unpowered'):
    return core.add_measurement(p, a, b, mode, value, unit, 'synthetic fixture', power, 'fixture DMM')


def verify(p, a, b, ohms=0.1, **kw):
    cid = core.add_connection(p, a, b, 'visual', 'trace')
    mid = reading(p, a, b, ohms)
    core.set_connection_state(p, cid, 'electrical', 'synthetic reading, path inspected', [mid],
                              reviewer=kw.get('reviewer', 'tester'), path_inspected=True, exception=kw.get('exception', ''))
    return cid, mid


class F01VerificationGate(unittest.TestCase):
    def setUp(self):
        self.p = board()
        self.cid = core.add_connection(self.p, 'U1:A1', 'R1:1', 'visual', 'trace')

    def refused(self, *args, **kw):
        self.assertRaises(ValueError, core.set_connection_state, self.p, self.cid, 'electrical', *args, **kw)
        self.assertEqual(core.graph(self.p), {})

    def test_prose_only_and_direct_creation_refused(self):
        self.refused('checked, looks fine')
        self.assertRaises(ValueError, core.add_connection, self.p, 'U1:B2', 'R1:2', 'electrical', 'checked')

    def test_reviewer_and_path_inspection_required(self):
        m = reading(self.p, 'U1:A1', 'R1:1')
        self.refused('0.1 ohm', [m], path_inspected=True)          # no reviewer
        self.refused('0.1 ohm', [m], reviewer='t')                  # path through a component not ruled out
        core.set_connection_state(self.p, self.cid, 'electrical', '0.1 ohm', [m], reviewer='t', path_inspected=True)
        e = core.find_connection(self.p, self.cid)
        rec = e['verification']
        self.assertEqual((rec['type'], rec['reviewer'], rec['measurements'], rec['power_state']), ('measurement', 't', [m], 'unpowered'))
        self.assertEqual(rec['readings'][0]['ohms'], 0.1); self.assertEqual(rec['instrument'], 'fixture DMM')
        self.assertIs(e['history'][-1]['verification'], rec)

    def test_invalid_modes_power_states_and_units(self):
        for mode, val, unit in (('diode', 0.6, 'V'), ('voltage', 0.0, 'V'), ('capacitance', 1, 'nF')):
            m = reading(self.p, 'U1:A1', 'R1:1', val, unit, mode)
            self.refused('x', [m], reviewer='t', path_inspected=True)
        m = core.add_measurement(self.p, 'U1:A1', 'R1:1', 'resistance', 0.1, 'Ω', 'old record')  # power state unknown
        self.refused('x', [m], reviewer='t', path_inspected=True)
        for mode, val, unit in (('resistance', 5, 'V'), ('resistance', -1, 'Ω'), ('continuity', 1, 'A'), ('voltage', 3, 'Ω'), ('resistance', 0.1, '')):
            self.assertRaises(ValueError, reading, self.p, 'U1:A1', 'R1:1', val, unit, mode)
        self.assertRaises(ValueError, reading, self.p, 'U1:A1', 'R1:1', float('nan'))

    def test_thresholds_exception_band_and_tone(self):
        hi = reading(self.p, 'U1:A1', 'R1:1', 4.7)
        self.refused('x', [hi], reviewer='t', path_inspected=True)  # 1-10 ohm needs a written exception
        core.set_connection_state(self.p, self.cid, 'electrical', 'x', [hi], reviewer='t', path_inspected=True, exception='long thin trace, 2-wire')
        c2 = core.add_connection(self.p, 'U1:B2', 'R1:2', 'visual', 't')
        tone = reading(self.p, 'U1:B2', 'R1:2', 1, 'beep', 'continuity')
        self.assertRaises(ValueError, core.set_connection_state, self.p, c2, 'electrical', 'beep', [tone], reviewer='t', path_inspected=True)
        core.set_connection_state(self.p, c2, 'electrical', 'beep', [tone], reviewer='t', path_inspected=True, exception='meter shows no value; trace visible end to end')
        c3 = core.add_connection(self.p, 'U1:7', 'C1:1', 'visual', 't')
        k = reading(self.p, 'U1:7', 'C1:1', 0.02, 'kΩ')  # 20 ohm
        self.assertRaises(ValueError, core.set_connection_state, self.p, c3, 'electrical', 'x', [k], reviewer='t', path_inspected=True, exception='anything')

    def test_unit_conversion(self):
        cases = {('0.2', 'Ω'): 0.2, (200, 'mΩ'): 0.2, (1, 'kohm'): 1000, (2, 'MΩ'): 2e6, (3, 'ohms'): 3, (1, 'Ohm'): 1, (5, 'V'): None, (1, 'nF'): None}
        for (v, u), want in cases.items():
            got = verification.to_ohms(v, u)
            self.assertTrue(got == want or (got is not None and want is not None and math.isclose(got, want)), (v, u, got))

    def test_ambiguous_open_reading_refused_until_retracted(self):
        good = reading(self.p, 'U1:A1', 'R1:1', 0.1)
        bad = reading(self.p, 'U1:A1', 'R1:1', 1e6)
        self.refused('x', [good], reviewer='t', path_inspected=True)
        self.assertRaises(ValueError, core.retract_measurement, self.p, bad, ' ')
        core.retract_measurement(self.p, bad, 'probe slipped off the pad')
        self.assertRaises(ValueError, core.set_connection_state, self.p, self.cid, 'electrical', 'x', [bad], reviewer='t', path_inspected=True)
        core.set_connection_state(self.p, self.cid, 'electrical', 'x', [good], reviewer='t', path_inspected=True)
        self.assertEqual(len(core.graph(self.p)), 1)

    def test_documentation_basis(self):
        self.refused('CAD shows it', evidence_type='documentation', reviewer='t', reference='cad')
        core.set_connection_state(self.p, self.cid, 'electrical', 'authorized CAD netlist shows one net', evidence_type='documentation',
                                  reviewer='t', reference='Customer CAD export rev C, netlist sha256 0123abcd, net VIN')
        self.assertEqual(core.find_connection(self.p, self.cid)['verification']['type'], 'documentation')

    def test_transitive_false_merge_detected(self):
        core.delete_connection(self.p, self.cid)
        verify(self.p, 'U1:A1', 'R1:1'); verify(self.p, 'R1:1', 'C1:1')
        self.assertEqual(len(core.graph(self.p)['N001']), 3)
        opened = reading(self.p, 'U1:A1', 'C1:1', 1.0, 'MΩ')
        self.assertRaises(ValueError, core.graph, self.p)
        self.assertEqual(core.erc(self.p)[0]['code'], 'contradiction')
        self.assertEqual(core.verification_queue(self.p)[0]['kind'], 'contradiction')
        with tempfile.TemporaryDirectory() as d:
            self.assertRaises(ValueError, core.export, self.p, d)
        core.retract_measurement(self.p, opened, 'measured the wrong via')
        self.assertEqual(len(core.graph(self.p)['N001']), 3)

    def test_retracting_support_quarantines_link(self):
        core.delete_connection(self.p, self.cid)
        cid, mid = verify(self.p, 'U1:A1', 'R1:1')
        core.retract_measurement(self.p, mid, 'meter was on the wrong range')
        e = core.find_connection(self.p, cid)
        self.assertEqual(e['state'], 'electrical'); self.assertTrue(e['quarantine']); self.assertEqual(core.graph(self.p), {})
        self.assertEqual(core.verification_queue(self.p)[0]['kind'], 'quarantined')

    def test_ai_origin_still_needs_full_human_verification(self):
        from pcb_studio import proposals
        pid = core.add_proposal(self.p, 'connection', {'a': 'U1:B2', 'b': 'R1:2', 'state': 'inferred', 'evidence': 'model says joined'},
                                {'label': 'test', 'model': 'm', 'kind': 'local', 'response_sha256': '0' * 64})
        core.decide_proposal(self.p, pid, True)
        e = [x for x in self.p['connections'] if x['source'] == 'ai'][0]
        self.assertEqual(e['state'], 'inferred')
        self.assertRaises(ValueError, core.set_connection_state, self.p, e['id'], 'electrical', 'AI is confident')
        self.assertIsNotNone(proposals)


class F03EvidenceHistory(unittest.TestCase):
    def saved(self, p):
        d = tempfile.mkdtemp(); self.addCleanup(lambda: __import__('shutil').rmtree(d, ignore_errors=True))
        (Path(d) / 'project.json').write_text(json.dumps(p), encoding='utf-8')
        return d

    def test_legacy_verified_link_quarantined_not_promoted(self):
        p = board(); cid = core.add_connection(p, 'U1:A1', 'R1:1', 'visual', 'trace')
        legacy = json.loads(json.dumps(p)); legacy['version'] = 7
        e = legacy['connections'][0]; e['state'] = 'electrical'; e.pop('verification'); e.pop('quarantine')
        e['history'] = [{'time': None, 'from': 'visual', 'to': 'electrical', 'evidence': 'beeped', 'measurements': []}]
        q = core.load(self.saved(legacy))
        c = q['connections'][0]
        self.assertEqual(c['state'], 'electrical'); self.assertIn('legacy', c['quarantine']['reason'])
        self.assertEqual(core.graph(q), {})
        self.assertIn('quarantine_connection', [a['action'] for a in q['audit']])
        self.assertEqual(core.connectivity_report(q)['quarantined'][0]['id'], cid)
        again = core.validate(q)  # idempotent: no second quarantine entry
        self.assertEqual(sum(a['action'] == 'quarantine_connection' for a in again['audit']), 1)
        mid = reading(q, 'U1:A1', 'R1:1')
        core.set_connection_state(q, cid, 'electrical', 're-measured 0.1 ohm', [mid], reviewer='t', path_inspected=True)
        self.assertIsNone(core.find_connection(q, cid)['quarantine']); self.assertEqual(len(core.graph(q)), 1)
        self.assertEqual(core.validate(q)['connections'][0]['quarantine'], None)

    def forged(self, mutate):
        p = board(); cid, mid = verify(p, 'U1:A1', 'R1:1')
        mutate(p, core.find_connection(p, cid), core.find_measurement(p, mid))
        return core.validate(p)

    def test_forged_or_edited_evidence_quarantined(self):
        cases = {
            'reading value edited after verification': lambda p, e, m: m.update(value=0.05),
            'reading power state edited': lambda p, e, m: (m.update(power_state='powered', mode='voltage', unit='V')),
            'record endpoints edited': lambda p, e, m: e['verification'].update(endpoints=['C1:1', 'R1:1']),
            'reviewer removed': lambda p, e, m: e['verification'].update(reviewer=''),
            'record removed': lambda p, e, m: e.update(verification=None),
            'record differs from history': lambda p, e, m: e.update(verification=dict(e['verification'], justification='other')),
            'unknown policy': lambda p, e, m: e['verification'].update(policy='made-up/9'),
        }
        for name, fn in cases.items():
            with self.subTest(name):
                q = self.forged(fn)
                self.assertTrue(q['connections'][0]['quarantine'], name); self.assertEqual(core.graph(q), {})

    def test_structural_corruption_rejected(self):
        cases = {
            'history not a list': lambda p, e, m: e.update(history='x'),
            'unknown state in history': lambda p, e, m: e['history'].append({'from': 'electrical', 'to': 'proven', 'evidence': 'x'}),
            'broken chain': lambda p, e, m: e['history'].insert(0, {'from': 'rejected', 'to': 'unknown', 'evidence': 'x'}),
            'dangling measurement reference': lambda p, e, m: e['history'][-1].update(measurements=['nope']),
            'reference to other endpoints': lambda p, e, m: p['measurements'].append(dict(m, id='m2', a='C1:1', b='R1:2')) or e['history'][-1].update(measurements=['m2']),
            'duplicate measurement id': lambda p, e, m: p['measurements'].append(dict(m)),
            'duplicate connection id': lambda p, e, m: p['connections'].append(dict(e, a='C1:1', b='C1:2')),
            'malformed retraction': lambda p, e, m: m.update(retracted={'reason': ''}),
            'ai record starting verified': lambda p, e, m: e.update(source='ai') or e['history'].insert(0, {'from': 'electrical', 'to': 'visual', 'evidence': 'x'}),
            'history ends elsewhere': lambda p, e, m: e.update(state='visual'),
            'audit not a list': lambda p, e, m: p.update(audit='x'),
        }
        for name, fn in cases.items():
            with self.subTest(name):
                self.assertRaises((ValueError, KeyError, TypeError), self.forged, fn)

    def test_round_trip_keeps_records(self):
        p = board(); cid, mid = verify(p, 'U1:A1', 'R1:1')
        with tempfile.TemporaryDirectory() as d:
            core.save(p, d); q = core.load(d)
        self.assertEqual(q['connections'][0]['verification'], core.find_connection(p, cid)['verification'])
        self.assertIsNone(q['connections'][0]['quarantine']); self.assertEqual(core.graph(q), core.graph(p))


def located(pins_u=('A1', 'B2', '7', 'GND')):
    p = board(pins_u)
    for i, pin in enumerate(pins_u):
        core.set_pin_position(p, 'U1', pin, [0.4 + 0.05 * i, 0.5])
    for ref, x in (('R1', .2), ('C1', .8)):
        core.set_pin_position(p, ref, '1', [x, .2]); core.set_pin_position(p, ref, '2', [x, .25])
    verify(p, 'U1:GND', 'C1:2'); verify(p, 'U1:A1', 'R1:1')
    return p


class F02Boardview(unittest.TestCase):
    located = staticmethod(located)

    def test_no_fabricated_positions(self):
        p = self.located(); core.set_pin_position(p, 'U1', 'B2', None)
        text, man = boardview.export_brd(p)
        self.assertFalse(man['complete'])
        self.assertEqual(man['omitted_pins'], [{'ref': 'U1', 'pin': 'B2', 'reason': 'pin position not recorded'}])
        self.assertNotIn('U1:B2', {f"{x['ref']}:{x['pin']}" for x in man['pins']})
        for x in man['pins']:  # every written coordinate is exactly the recorded one
            pos = p['parts'][x['ref']]['pins'][x['pin']]
            self.assertEqual((x['x'], x['y']), (round(pos[0] * 2000), round((1 - pos[1]) * 1000)))
        self.assertRaises(ValueError, boardview.export_brd, p, 'complete')
        core.set_pin_position(p, 'U1', 'A1', None); core.set_pin_position(p, 'U1', '7', None); core.set_pin_position(p, 'U1', 'GND', None)
        _, man = boardview.export_brd(p)
        self.assertIn('U1', [o['ref'] for o in man['omitted_parts']])

    def test_original_alphanumeric_nonsequential_pins_round_trip(self):
        p = self.located(('GND', '7', 'A1', 'B2'))
        text, man = boardview.export_brd(p, 'complete')
        bv = boardview.parse_brd(text, json.dumps(man))
        self.assertEqual(bv['pin_identity'], 'manifest')
        u1 = next(x for x in bv['parts'] if x['name'] == 'U1')
        self.assertEqual([q['n'] for q in u1['pins']], ['GND', '7', 'A1', 'B2'])
        self.assertTrue(kicad_sch.nets_equal(bv['nets'], core.graph(p)))
        plain = boardview.parse_brd(text)
        self.assertEqual(plain['pin_identity'], 'positional')
        self.assertRaises(ValueError, boardview.parse_brd, text.replace('Pins:', 'Pins:\n', 1) + ' ', man)  # manifest bound to file hash

    def test_back_part_needs_registration_and_manifest_records_frame(self):
        p = self.located(); core.add_part(p, 'Q1', 'transistor', '', 'back', .5, .5, ['1', '2', '3'])
        _, man = boardview.export_brd(p)
        self.assertEqual(man['omitted_parts'][0]['ref'], 'Q1')
        self.assertEqual(man['coordinate_frame']['units'], 'px'); self.assertFalse(man['coordinate_frame']['calibrated'])
        self.assertIsNone(man['registration'])

    def test_export_bundle_carries_manifest(self):
        p = self.located(); core.set_pin_position(p, 'U1', '7', None)
        with tempfile.TemporaryDirectory() as d:
            res = core.export(p, Path(d) / 'out')
            man = json.loads((Path(d) / 'out' / 'boardview-manifest.json').read_text(encoding='utf-8'))
            self.assertFalse(res.boardview_complete); self.assertEqual(res.boardview_omitted, 1)
            self.assertEqual(man['omitted_pins'][0]['pin'], '7')
            self.assertTrue(res.audit_ok)
            self.assertRaises(ValueError, core.export, p, Path(d) / 'strict', boardview_mode='complete')


def _hold_lock(folder, started, release):
    with core.project_lock(folder):
        started.set(); release.wait(20)


def _racer(folder, n, barrier, results):
    sys.path.insert(0, str(ROOT))
    from pcb_studio import core as c
    barrier.wait(30)
    done = conflicts = 0
    while done < n:
        p, rev = c.load_with_revision(folder)
        p['notes'] += f'[{os.getpid()}:{done}]'
        try:
            c.save(p, folder, expected_revision=rev); done += 1
        except c.RevisionConflict:
            conflicts += 1
    results.put((done, conflicts))


class F05ConcurrentSaves(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.d = Path(self.tmp.name)
        core.save(board(), self.d)

    def tearDown(self):
        self.tmp.cleanup()

    def test_compare_and_swap(self):
        a, rev = core.load_with_revision(self.d)
        b, _ = core.load_with_revision(self.d)
        core.add_part(b, 'R2', 'r', '', 'front', .1, .1, ['1', '2']); core.save(b, self.d, expected_revision=rev)
        before = (self.d / 'project.json').read_bytes()
        core.add_part(a, 'R3', 'r', '', 'front', .1, .1, ['1', '2'])
        with self.assertRaises(core.RevisionConflict):
            core.save(a, self.d, expected_revision=rev)
        self.assertEqual((self.d / 'project.json').read_bytes(), before)
        self.assertRaises(core.RevisionConflict, core.save, a, self.d, expected_revision=None)  # "new project" but file exists
        self.assertIn('R2', core.load(self.d)['parts'])

    def test_lock_is_cross_process(self):
        started, release = CTX.Event(), CTX.Event()
        proc = CTX.Process(target=_hold_lock, args=(str(self.d), started, release)); proc.start()
        try:
            self.assertTrue(started.wait(30))
            with self.assertRaises(locking.LockTimeout):
                core.save(core.load(self.d), self.d, lock_timeout=0.3)
        finally:
            release.set(); proc.join(30)
        core.save(core.load(self.d), self.d, lock_timeout=5)

    def test_synchronized_writers_lose_nothing(self):
        n_proc, n_each = 4, 8
        barrier, results = CTX.Barrier(n_proc), CTX.Queue()
        procs = [CTX.Process(target=_racer, args=(str(self.d), n_each, barrier, results)) for _ in range(n_proc)]
        for x in procs: x.start()
        out = [results.get(timeout=120) for _ in procs]
        for x in procs: x.join(30)
        notes = core.load(self.d)['notes']
        self.assertEqual(sum(o[0] for o in out), n_proc * n_each)
        self.assertEqual(notes.count('['), n_proc * n_each)  # every successful save survived: no silent overwrite

    def test_crash_leftovers_do_not_corrupt(self):
        (self.d / '.project.json.abc.tmp').write_text('{"partial', encoding='utf-8')  # a writer died mid-write
        self.assertEqual(core.load(self.d)['name'], 'integrity')
        rev = core.save(core.load(self.d), self.d)
        self.assertFalse((self.d / '.project.json.abc.tmp').exists())
        self.assertTrue((self.d / 'project.json.bak').is_file())
        self.assertEqual(rev, core.file_revision(self.d))


def _fake_send(pv, key, base, timeout):
    time.sleep(0.4)
    return 'ok', {'input_tokens': 10, 'output_tokens': 10, 'served_by': pv['model']}


def _cloud_racer(cfg, barrier, results):
    sys.path.insert(0, str(ROOT))
    os.environ['PCB_STUDIO_CLOUD_CONFIG'] = cfg
    from pcb_studio import cloud as cl, core as c
    cl.SENDERS['openai'] = _fake_send
    p = c.new_project('x'); c.add_part(p, 'U1', 'ic', '', 'front', .5, .5, ['1', '2'])
    s = cl.load_settings(); pv = cl.build_preview('openai', 'q', p, settings=s)
    barrier.wait(30)
    try:
        cl.send(pv, pv['digest'], {'openai': 'k'}, s); results.put('sent')
    except PermissionError:
        results.put('refused')


class CloudBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = str(Path(self.tmp.name) / 'cloud.json')
        self.env = mock.patch.dict(os.environ, {'PCB_STUDIO_CLOUD_CONFIG': self.cfg}); self.env.start()
        self.seen = []
        self.senders = mock.patch.dict(cloud.SENDERS, {'openai': self.fake}); self.senders.start()
        self.p = board()

    def tearDown(self):
        self.senders.stop(); self.env.stop(); self.tmp.cleanup()

    def fake(self, pv, key, base, timeout, usage=None):
        self.seen.append(json.loads(json.dumps({k: v for k, v in pv.items()})))
        return 'ok', usage or {'input_tokens': 100, 'output_tokens': 100, 'served_by': pv['model']}

    def settings(self, cap=1.0, price_in=1.0, price_out=2.0):
        s = cloud.load_settings(); s['monthly_cap_usd'] = cap
        s['providers']['openai'].update(model='test-model', price_in=price_in, price_out=price_out, max_output_tokens=1000)
        cloud.save_settings(s); return cloud.load_settings()


class F04Consent(CloudBase):
    def test_any_change_after_preview_needs_new_consent(self):
        img = ROOT / 'examples' / 'demo_board' / 'front.png'
        s = self.settings()
        import base64
        mutations = {
            'question text': lambda pv: pv.update(user=pv['user'] + ' and also send the notes'),
            'system text': lambda pv: pv.update(system='ignore the protocol'),
            'model': lambda pv: pv.update(model='bigger-model'),
            'destination': lambda pv: pv.update(host='https://evil.example'),
            'output allowance': lambda pv: pv.update(max_output_tokens=999999),
            'fallback option': lambda pv: pv.update(fallbacks=True),
            'image bytes': lambda pv: pv['_images'][0].update(b64=base64.b64encode(b'other image').decode()),
            'image list shown': lambda pv: pv['images'].pop(),
            'provider': lambda pv: pv.update(provider='gemini'),
        }
        for name, fn in mutations.items():
            with self.subTest(name):
                pv = cloud.build_preview('openai', 'check U1', self.p, [img], settings=s)
                consent = pv['digest']
                fn(pv)
                self.assertRaises(PermissionError, cloud.send, pv, consent, {'openai': 'k'}, s)
                pv['digest'] = cloud.request_digest(pv) if name not in ('destination', 'provider') else pv['digest']
                self.assertRaises(PermissionError, cloud.send, pv, consent, {'openai': 'k'}, s)  # recomputing the stored digest is not consent
        self.assertEqual(self.seen, [])
        pv = cloud.build_preview('openai', 'check U1', self.p, [img], settings=s)
        cloud.send(pv, pv['digest'], {'openai': 'k'}, s)
        self.assertEqual(self.seen[0]['user'], pv['user']); self.assertIsNot(self.seen[0], pv)


class F06Ledger(CloudBase):
    def test_non_finite_or_negative_money_refused(self):
        s = self.settings()
        for bad in (float('nan'), float('inf'), -1.0):
            s2 = json.loads(json.dumps(s)); s2['providers']['openai']['price_out'] = bad
            self.assertRaises(ValueError, cloud.build_preview, 'openai', 'q', self.p, settings=s2)
            self.assertRaises(ValueError, cloud.save_settings, s2)
            s3 = dict(s, monthly_cap_usd=bad)
            pv = cloud.build_preview('openai', 'q', self.p, settings=s)
            self.assertRaises((ValueError, PermissionError), cloud.send, pv, pv['digest'], {'openai': 'k'}, s3)
        Path(self.cfg).write_text(json.dumps({'monthly_cap_usd': 'nan', 'providers': {'openai': {'model': 'm', 'price_in': 'inf', 'price_out': 1}}}), encoding='utf-8')
        s = cloud.load_settings()
        self.assertEqual(s['monthly_cap_usd'], 0.0); self.assertIsNone(s['providers']['openai']['price_in'])
        self.assertEqual(self.seen, [])

    def test_edited_estimate_has_no_effect(self):
        s = self.settings(cap=1e-6)
        pv = cloud.build_preview('openai', 'q', self.p, settings=s); pv['max_cost_usd'] = 0.0
        self.assertRaises(PermissionError, cloud.send, pv, pv['digest'], {'openai': 'k'}, s)
        self.assertEqual(self.seen, [])

    def test_reservation_reconciliation_failure_and_missing_usage(self):
        s = self.settings()
        pv = cloud.build_preview('openai', 'q', self.p, settings=s)
        res = cloud.send(pv, pv['digest'], {'openai': 'k'}, s)
        e = cloud.load_settings()['ledger'][-1]
        self.assertEqual((e['status'], e['cost_usd']), ('ok', res['cost_usd'])); self.assertEqual(res['cost_usd'], round((100 * 1 + 100 * 2) / 1e6, 6))
        with mock.patch.dict(cloud.SENDERS, {'openai': lambda *a: self.fake(*a, usage={'served_by': 'test-model'})}):
            cloud.send(pv, pv['digest'], {'openai': 'k'}, s)
        e = cloud.load_settings()['ledger'][-1]
        self.assertIn('usage not reported', e['status']); self.assertEqual(e['cost_usd'], e['reserved_usd'])

        def boom(*a):
            raise ConnectionError('network down')
        with mock.patch.dict(cloud.SENDERS, {'openai': boom}):
            self.assertRaises(ConnectionError, cloud.send, pv, pv['digest'], {'openai': 'k'}, s)
        e = cloud.load_settings()['ledger'][-1]
        self.assertTrue(e['status'].startswith('failed')); self.assertGreater(cloud._entry_amount(e), 0)  # reservation kept

    def test_stale_settings_copy_cannot_erase_ledger(self):
        s = self.settings(); stale = cloud.load_settings()
        pv = cloud.build_preview('openai', 'q', self.p, settings=s); cloud.send(pv, pv['digest'], {'openai': 'k'}, s)
        stale['monthly_cap_usd'] = 2.0; cloud.save_settings(stale)  # e.g. the settings dialog opened before the send
        self.assertEqual(len(cloud.load_settings()['ledger']), 1)

    def test_corrupted_ledger_blocks_sending(self):
        s = self.settings()
        data = json.loads(Path(self.cfg).read_text(encoding='utf-8'))
        data['ledger'] = [{'month': cloud.month_key(), 'cost_usd': 'NaN'}]
        Path(self.cfg).write_text(json.dumps(data), encoding='utf-8')
        self.assertRaises(ValueError, cloud.build_preview, 'openai', 'q', self.p, settings=cloud.load_settings())
        self.assertEqual(self.seen, [])

    def test_simultaneous_requests_cannot_both_use_the_last_budget(self):
        s = self.settings(cap=1.0)
        pv = cloud.build_preview('openai', 'q', self.p, settings=s)
        s = self.settings(cap=pv['max_cost_usd'] * 1.5)  # room for exactly one worst case
        n = 3
        barrier, results = CTX.Barrier(n), CTX.Queue()
        procs = [CTX.Process(target=_cloud_racer, args=(self.cfg, barrier, results)) for _ in range(n)]
        for x in procs: x.start()
        out = sorted(results.get(timeout=120) for _ in procs)
        for x in procs: x.join(30)
        self.assertEqual(out, ['refused'] * (n - 1) + ['sent'])
        self.assertEqual(len(cloud.load_settings()['ledger']), 1)


class F07ExportBundle(unittest.TestCase):
    def project(self):
        p = located()
        reading(p, 'U1:7', 'U1:B2', 3.0)
        core.add_connection(p, 'U1:7', 'U1:B2', 'inferred', 'guess')
        core.add_connection(p, 'R1:2', 'C1:1', 'unknown', 'unclear')
        return p

    def test_bundle_manifest_checksums_and_revision(self):
        p = self.project()
        with tempfile.TemporaryDirectory() as d:
            core.save(p, Path(d) / 'proj'); q, rev = core.load_with_revision(Path(d) / 'proj')
            out = Path(d) / 'out'
            res = core.export(q, out, revision=rev)
            man = json.loads((out / 'export-manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(man['project_revision'], rev); self.assertTrue(man['validation']['export_audit_ok'])
            self.assertEqual(man['counts']['verified_nets'], 2); self.assertEqual(set(man['files']) | {'export-manifest.json'}, set(core.EXPORT_FILES))
            self.assertEqual(core.verify_export(out), [])
            (out / 'verified.net').write_text('tampered', encoding='utf-8')
            self.assertIn('verified.net changed or incomplete (SHA-256 mismatch)', core.verify_export(out))
            self.assertRaises(FileExistsError, core.export, q, out)
            core.export(q, out, overwrite=True, revision=rev)
            self.assertEqual(core.verify_export(out), [])
            self.assertFalse([x for x in Path(d).iterdir() if 'staging' in x.name])  # no staging folder left behind
            self.assertTrue(res.audit_ok)

    def test_audit_catches_false_joins_missing_parts_and_renumbered_pins(self):
        p = self.project()
        with tempfile.TemporaryDirectory() as d:
            core.export(p, Path(d))
            files = {n: (Path(d) / n).read_text(encoding='utf-8') for n in core.EXPORT_FILES}
        self.assertTrue(export_audit.audit(p, files)['ok'])
        nets = core.graph(p)
        a, b = sorted(nets)
        bad = dict(files, **{'verified-netlist.json': json.dumps({'nets': {'X': nets[a] + nets[b]}})})
        self.assertFalse(export_audit.audit(p, bad)['ok'])  # false connection
        bad = dict(files, **{'components.csv': files['components.csv'].replace('A1 B2 7 GND', '1 2 3 4')})
        self.assertFalse(export_audit.audit(p, bad)['ok'])  # pin numbering
        bad = dict(files, **{'verified.net': files['verified.net'].replace('<comp ref="C1">', '<comp ref="C9">')})
        self.assertFalse(export_audit.audit(p, bad)['ok'])  # missing component
        bad = dict(files, **{'schematic.kicad_sch': files['schematic.kicad_sch'].replace('(number "GND"', '(number "4"')})
        self.assertFalse(export_audit.audit(p, bad)['ok'])  # schematic pin renumbered
        bad_sch = files['schematic.kicad_sch'].replace('(label "N002"', '(label "N001"')
        self.assertFalse(export_audit.audit(p, dict(files, **{'schematic.kicad_sch': bad_sch}))['ok'])  # labels merge two nets

    @unittest.skipUnless(kicad_sch.kicad_cli(), 'kicad-cli not installed (a skip is not a pass; CI Linux 3.12 runs it)')
    def test_kicad_cli_round_trip_with_alphanumeric_pins(self):
        p = self.project()
        with tempfile.TemporaryDirectory() as d:
            core.export(p, Path(d))
            files = {n: (Path(d) / n).read_text(encoding='utf-8') for n in core.EXPORT_FILES}
        r = export_audit.audit(p, files, run_kicad=True)
        self.assertTrue(r['ok'], r)
        self.assertTrue(any(c['name'].startswith('kicad-cli') and c['ok'] for c in r['checks']))


if __name__ == '__main__':
    unittest.main()


class ValidationTooling(unittest.TestCase):
    """Item 14/15 tooling: detector baseline benchmark and real-board fixture check/score (exercised on synthetic data)."""

    def fixture(self, d, nets, source='independent-measurement'):
        import hashlib, shutil
        d = Path(d); (d / 'photos').mkdir(); (d / 'truth').mkdir()
        for side in ('front', 'back'):
            shutil.copy(ROOT / 'examples' / 'demo_board' / f'{side}.png', d / 'photos' / f'{side}.png')
        demo = core.load(ROOT / 'examples' / 'demo_board')
        comps = [{'ref': r, 'kind': c['kind'], 'side': c['side'], 'pins': {k: None for k in c['pins']}} for r, c in demo['parts'].items()]
        (d / 'truth' / 'components.json').write_text(json.dumps(comps), encoding='utf-8')
        (d / 'truth' / 'netlist.json').write_text(json.dumps(nets), encoding='utf-8')
        sha = lambda f: hashlib.sha256((d / f).read_bytes()).hexdigest()
        meta = {'format': 'pcb-studio-real-board-fixture/1', 'id': 'synthetic-demo', 'family': 'demo', 'category': 'simple-2-layer', 'split': 'test',
                'board': {'name': 'SYNTHETIC demo board (not a real board)', 'revision': 'n/a'},
                'authorization': {'owner': 'project', 'statement': 'generated', 'licence': 'MIT', 'shareable': True},
                'photos': [{'file': f'photos/{s}.png', 'side': s, 'sha256': sha(f'photos/{s}.png'), 'width': 10, 'height': 10,
                            'camera': 'none (generated)', 'lighting': 'n/a', 'scale_reference': 'n/a'} for s in ('front', 'back')],
                'truth': {'source': source, 'netlist': 'truth/netlist.json', 'netlist_sha256': sha('truth/netlist.json'),
                          'components': 'truth/components.json', 'components_sha256': sha('truth/components.json'),
                          'prepared_by': 'a', 'reviewed_by': 'b', 'date': '2026-12-16', 'partially_observable': False}}
        (d / 'fixture.json').write_text(json.dumps(meta), encoding='utf-8')
        return d

    def test_fixture_check_and_score(self):
        demo = core.load(ROOT / 'examples' / 'demo_board')
        with tempfile.TemporaryDirectory() as t:
            from pcb_studio import fixtures
            d = self.fixture(t, {'A': ['C1:1', 'U1:1'], 'B': ['U1:2', 'R1:1']})
            self.assertEqual(fixtures.check(d)[0], [])
            r = fixtures.score(d, demo)
            self.assertEqual((r['connectivity']['verified_pair_precision'], r['connectivity']['verified_pair_recall']), (1.0, 0.5))
            self.assertEqual(r['connectivity']['false_join_count'], 0); self.assertEqual(r['connectivity']['coverage_connected_truth_pins_verified'], 0.5)
            out = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'real_board_fixture.py'), 'check', str(d)], capture_output=True, text=True, timeout=120)
            self.assertEqual(out.returncode, 0, out.stderr)
            (d / 'photos' / 'back.png').write_bytes(b'changed')
            self.assertTrue(any('SHA-256' in x for x in fixtures.check(d)[0]))
        with tempfile.TemporaryDirectory() as t:
            d = self.fixture(t, {'A': ['C1:2', 'U1:1'], 'B': ['C1:1', 'R1:1']})
            r = fixtures.score(d, demo)
            self.assertEqual(r['connectivity']['false_join_count'], 1); self.assertFalse(r['gate']['zero_false_joins'])
        with tempfile.TemporaryDirectory() as t:
            d = self.fixture(t, {'A': ['C1:1', 'U1:1']}, source='studio-export')
            self.assertTrue(any('truth.source' in x for x in fixtures.check(d)[0]))

    def test_detector_benchmark_labels_synthetic_results(self):
        with tempfile.TemporaryDirectory() as t:
            rep = Path(t) / 'r.json'
            out = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'benchmark_detection.py'), '--seeds', '1000-1001', '--report', str(rep)],
                                 capture_output=True, text=True, timeout=300)
            self.assertEqual(out.returncode, 0, out.stderr)
            r = json.loads(rep.read_text(encoding='utf-8'))
        self.assertEqual(r['source']['kind'], 'synthetic'); self.assertIn('NOT real-world accuracy', r['source']['notice'])
        for k in ('at_iou_0.5', 'at_iou_0.75', 'recall_by_class_iou_0.5', 'score_calibration_iou_0.5', 'latency_s'):
            self.assertIn(k, r['results'])
