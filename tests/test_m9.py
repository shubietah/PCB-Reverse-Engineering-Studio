"""M9: local-only web UI — loopback binding, session token, Host/Origin checks, bounded JSON, revision
conflicts, and that every core evidence rule still applies through the API."""
import http.client, json, shutil, tempfile, unittest
from pathlib import Path
from pcb_studio import core, web

ROOT = Path(__file__).resolve().parent.parent


class WebBase(unittest.TestCase):
    single = False

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.ws = Path(self.tmp.name)
        self.proj = self.ws if self.single else self.ws / 'demo'
        if self.single:
            for f in (ROOT / 'examples' / 'demo_board').iterdir():
                shutil.copy(f, self.ws)
        else:
            shutil.copytree(ROOT / 'examples' / 'demo_board', self.proj)
        self.srv = web.LocalServer(self.ws); self.srv.start()
        self.pid = '_' if self.single else 'demo'

    def tearDown(self):
        self.srv.stop(); self.tmp.cleanup()

    def req(self, method, path, body=None, token=True, headers=None, raw=None):
        c = http.client.HTTPConnection('127.0.0.1', self.srv.port, timeout=10)
        h = {'Host': f'127.0.0.1:{self.srv.port}'}
        if token:
            h['X-PCB-Token'] = self.srv.token if token is True else token
        data = raw
        if body is not None:
            data = json.dumps(body).encode(); h['Content-Type'] = 'application/json'
        h.update(headers or {})
        c.request(method, path, body=data, headers=h)
        r = c.getresponse(); payload = r.read(); c.close()
        ctype = r.getheader('Content-Type', '')
        return r.status, (json.loads(payload) if 'json' in ctype else payload), dict(r.getheaders())

    def state(self):
        return self.req('GET', f'/api/v1/projects/{self.pid}')[1]

    def act(self, action, args, rev=None):
        return self.req('POST', f'/api/v1/projects/{self.pid}/action', {'rev': rev or self.state()['rev'], 'action': action, 'args': args})


class Security(WebBase):
    def test_only_loopback(self):
        for host in ('0.0.0.0', '192.168.1.10', 'example.com', '::'):
            with self.assertRaises(ValueError):
                web.LocalServer(self.ws, host=host)
        self.assertTrue(self.srv.url.startswith('http://127.0.0.1:') and '#token=' in self.srv.url)

    def test_token_required_and_compared(self):
        self.assertEqual(self.req('GET', '/api/v1/projects', token=False)[0], 401)
        self.assertEqual(self.req('GET', '/api/v1/projects', token='x' * 43)[0], 401)
        st, data, _ = self.req('GET', '/api/v1/projects')
        self.assertEqual((st, [p['id'] for p in data['projects']]), (200, ['demo']))

    def test_host_and_origin_checked(self):
        self.assertEqual(self.req('GET', '/api/v1/info', headers={'Host': f'evil.example:{self.srv.port}'})[0], 421)
        self.assertEqual(self.req('GET', '/', headers={'Host': 'evil.example'})[0], 421)
        self.assertEqual(self.req('GET', '/api/v1/info', headers={'Origin': 'http://evil.example'})[0], 403)
        self.assertEqual(self.req('GET', '/api/v1/info', headers={'Origin': f'http://localhost:{self.srv.port}'})[0], 200)

    def test_static_page_has_no_data_and_strict_csp(self):
        st, body, h = self.req('GET', '/', token=False)
        self.assertEqual(st, 200)
        self.assertNotIn(b'Synthetic', body)
        self.assertIn("default-src 'none'", h['Content-Security-Policy'])
        self.assertNotIn('http', h['Content-Security-Policy'])
        self.assertEqual(h['X-Content-Type-Options'], 'nosniff')
        for f in ('app.js', 'app.css', 'index.html'):
            self.assertNotRegex((web.UI_DIR / f).read_text(), r'https?://(?!www\.w3\.org)', f)
        self.assertNotRegex((web.UI_DIR / 'app.js').read_text(), r'\.(innerHTML|outerHTML)\s*=|insertAdjacentHTML|eval\(|new Function')

    def test_paths_cannot_escape(self):
        for path in ('/../web.py', '/%2e%2e/web.py', '/webui/../web.py', '/api/v1/projects/..', '/api/v1/projects/..%2Fdemo',
                     '/api/v1/projects/demo/image/../../project.json', '/api/v1/projects/nope'):
            self.assertIn(self.req('GET', path)[0], (404,), path)
        st, img, h = self.req('GET', '/api/v1/projects/demo/image/back')
        self.assertEqual((st, h['Content-Type'], img[:4]), (200, 'image/png', b'\x89PNG'))
        p = core.load(self.proj); p['images']['front'] = '../outside.png'
        (self.ws / 'outside.png').write_bytes(b'\x89PNG')
        core._atomic_write(self.proj / 'project.json', json.dumps(p))
        st, body, _ = self.req('GET', '/api/v1/projects/demo/image/front')
        self.assertIn(st, (400, 404))  # core validation rejects the path; the server never reads the file
        self.assertNotEqual(body, b'\x89PNG')

    def test_bounded_json_bodies(self):
        path = '/api/v1/projects/demo/action'
        self.assertEqual(self.req('POST', path, raw=b'x', headers={'Content-Type': 'text/plain'})[0], 415)
        self.assertEqual(self.req('POST', path, raw=b'{', headers={'Content-Type': 'application/json'})[0], 400)
        # Declared size over the limit: refused from the header alone, before any body is read. (Sending the
        # whole oversized body would race the server closing the connection and fail with a broken pipe.)
        self.assertEqual(self.req('POST', path, raw=b'{}', headers={'Content-Type': 'application/json',
                                                                  'Content-Length': str(web.MAX_BODY + 1)})[0], 413)
        self.assertEqual(self.req('PUT', path, body={})[0], 405)
        self.assertEqual(self.act('eval', {})[0], 400)


class EvidenceRules(WebBase):
    def test_add_and_reclassify_follow_core_rules(self):
        st, r, _ = self.act('add_connection', {'a': 'R1:2', 'b': 'U1:3', 'state': 'visual', 'evidence': 'trace seen'})
        self.assertEqual(st, 200)
        e = [c for c in r['project']['connections'] if c['id'] == r['result']][0]
        self.assertEqual((e['source'], e['state']), ('manual', 'visual'))
        self.assertNotIn('R1:2', {x for v in r['project']['nets'].values() for x in v})
        self.assertEqual(self.act('add_connection', {'a': 'R1:2', 'b': 'C1:1', 'state': 'electrical', 'evidence': ' '})[0], 400)
        self.assertEqual(self.act('add_connection', {'a': 'R1:2', 'b': 'U1:3', 'state': 'visual', 'evidence': 'dup'})[0], 400)
        st, m, _ = self.act('add_measurement', {'a': 'R1:2', 'b': 'U1:3', 'mode': 'continuity', 'value': 0.4, 'unit': 'Ω',
                                                  'conditions': 'probes on pads', 'power_state': 'powered'})
        self.assertEqual(st, 400)  # continuity on a powered board is refused by core
        st, m, _ = self.act('add_measurement', {'a': 'R1:2', 'b': 'U1:3', 'mode': 'continuity', 'value': 0.4, 'unit': 'Ω',
                                                  'conditions': 'probes on pads', 'power_state': 'unpowered'})
        self.assertEqual(st, 200)
        st, r, _ = self.act('set_connection_state', {'id': e['id'], 'state': 'electrical', 'evidence': 'beeped unpowered',
                                                       'measurement_ids': [m['result']]})
        self.assertEqual(st, 400)  # v0.12: no reviewer and no path inspection -> refused by the same core policy
        self.assertEqual(self.act('set_connection_state', {'id': e['id'], 'state': 'electrical', 'evidence': 'x',
                                                           'measurement_ids': m['result']})[0], 400)  # wrong JSON type, not str()-ed
        st, r, _ = self.act('set_connection_state', {'id': e['id'], 'state': 'electrical', 'evidence': '0.4 ohm unpowered, trace inspected',
                                                       'measurement_ids': [m['result']], 'reviewer': 'web tech', 'path_inspected': True})
        self.assertEqual(st, 200)
        self.assertTrue(any({'R1:2', 'U1:3'} <= set(v) for v in r['project']['nets'].values()))
        audit = core.load(self.proj)['audit']
        self.assertEqual([a['action'] for a in audit[-2:]], ['set_connection_state', 'web_action'])

    def test_ai_proposal_accepted_only_as_candidate(self):
        p = core.load(self.proj)
        core.add_proposal(p, 'connection', {'a': 'R1:2', 'b': 'U1:3', 'state': 'inferred', 'claimed': 'verified', 'evidence': 'looks joined'},
                          {'label': 'test model', 'model': 'm', 'kind': 'local', 'response_sha256': '0' * 64})
        core.save(p, self.proj)
        pr = self.state()['proposals'][0]
        self.assertIn('R1:2', pr['description'])
        st, r, _ = self.act('decide_proposal', {'id': pr['id'], 'accept': True, 'note': 'plausible'})
        self.assertEqual(st, 200)
        e = [c for c in r['project']['connections'] if {c['a'], c['b']} == {'R1:2', 'U1:3'}][0]
        self.assertEqual((e['source'], e['state']), ('ai', 'inferred'))
        self.assertEqual(self.act('decide_proposal', {'id': pr['id'], 'accept': True})[0], 400)

    def test_stale_revision_changes_nothing(self):
        old = self.state()['rev']
        p = core.load(self.proj); p['notes'] = 'desktop edit'; core.save(p, self.proj)
        st, r, _ = self.act('set_notes', {'notes': 'web edit'}, rev=old)
        self.assertEqual(st, 409)
        self.assertEqual(core.load(self.proj)['notes'], 'desktop edit')
        self.assertEqual(self.act('set_notes', {'notes': 'web edit'})[0], 200)
        self.assertEqual(core.load(self.proj)['notes'], 'web edit')

    def test_analysis_report_and_export(self):
        st, a, _ = self.req('GET', '/api/v1/projects/demo/analysis')
        self.assertTrue(a['analysis']['ok']); self.assertIn('Coverage', a['summary'])
        st, html, h = self.req('GET', '/api/v1/projects/demo/report')
        self.assertEqual(st, 200); self.assertIn(b'reverse-engineering report', html); self.assertIn('sandbox', h['Content-Security-Policy'])
        st, r, _ = self.req('POST', '/api/v1/projects/demo/export', {'overwrite': False})
        self.assertEqual(st, 200); self.assertTrue((self.proj / 'exports' / 'schematic.kicad_sch').is_file())
        st, r, _ = self.req('POST', '/api/v1/projects/demo/export', {'overwrite': False})
        self.assertEqual((st, r.get('needs_overwrite')), (409, True))
        self.assertEqual(self.req('POST', '/api/v1/projects/demo/export', {'overwrite': True})[0], 200)

    def test_overlay_maps_other_side_through_registration(self):
        ov = self.state()['overlay']
        self.assertEqual(ov['front']['size'], [1320, 840])
        front = {x['ref']: x for x in ov['front']['parts']}
        self.assertTrue(front['C1']['own_side'])
        self.assertTrue(len(ov['front']['lines']) >= 4)

    def test_info_describes_api(self):
        st, info, _ = self.req('GET', '/api/v1/info')
        self.assertEqual(info['api'], 'v1'); self.assertIn('add_connection', info['actions'])
        self.assertEqual(set(info['states']), set(core.STATES))


class SingleProjectFolder(WebBase):
    single = True

    def test_folder_itself_is_the_project(self):
        st, data, _ = self.req('GET', '/api/v1/projects')
        self.assertEqual([p['id'] for p in data['projects']], ['_'])
        self.assertEqual(self.act('set_notes', {'notes': 'x'})[0], 200)


if __name__ == '__main__':
    unittest.main()


class IntegrityV012(WebBase):
    """v0.12: retraction quarantines through the API, exports name their revision, stale exports are refused."""

    def test_retract_quarantines_and_export_records_revision(self):
        s = self.state()
        m = next(x for x in s['measurements'] if x['id'] == 'demo-m1')
        self.assertEqual(self.act('retract_measurement', {'id': m['id'], 'reason': ' '})[0], 400)
        st, r, _ = self.act('retract_measurement', {'id': m['id'], 'reason': 'synthetic: probe slipped'})
        self.assertEqual(st, 200)
        c = next(x for x in r['project']['connections'] if x['id'] == 'demo-c1')
        self.assertTrue(c['quarantine']); self.assertIn('quarantined', c['label']); self.assertEqual(r['project']['nets'], {})
        self.assertEqual(r['project']['queue'][0]['kind'], 'quarantined')
        rev = r['project']['rev']
        st, _, _ = self.req('POST', f'/api/v1/projects/{self.pid}/export', {'rev': 'stale'})
        self.assertEqual(st, 409)
        st, out, _ = self.req('POST', f'/api/v1/projects/{self.pid}/export', {'rev': rev})
        self.assertEqual(st, 200); self.assertEqual(out['revision'], rev); self.assertTrue(out['audit_ok'])
        man = json.loads((self.proj / 'exports' / 'export-manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(man['project_revision'], rev); self.assertEqual(man['counts']['quarantined_records'], 1)
