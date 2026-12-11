"""M5: local AI manager, structured AI proposals with approval, optional cloud adapters (mocked, no network)."""
import json, os, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from pcb_studio import core, proposals, cloud, ai

ROOT = Path(__file__).resolve().parent.parent


def project():
    p = core.new_project('Secret customer board')
    p['notes'] = 'customer ACME confidential'
    core.add_part(p, 'U1', 'ic', 'A1', 'front', .5, .5, ['1', '2', '3'])
    core.add_part(p, 'R1', 'resistor', '', 'front', .2, .2, ['1', '2'])
    core.add_connection(p, 'U1:1', 'R1:1', 'visual', 'trace seen')
    return p


ANSWER = '''Here is my review.
```json
{"summary": "LDO-like part", "components": [{"reference": "u1", "candidate_marking": "A1", "candidate_mpn": "XYZ123", "evidence": "marking", "uncertainty": "high"},
  {"reference": "R1", "candidate_mpn": null}, {"reference": "Q7", "candidate_mpn": "BC847"}],
 "candidate_connections": [{"a": "U1:2", "b": "R1:2", "status": "verified", "evidence": "looks connected"},
  {"a": "U1:3", "b": "R1:2", "status": "visual", "evidence": "trace"}, {"a": "U1:1", "b": "R1:1", "status": "inferred"},
  {"a": "U1:9", "b": "R1:2", "status": "inferred"}],
 "next_checks": [{"endpoints": ["U1:2", "R1:2"], "method": "continuity", "conditions": "unpowered", "reason": "confirm"}],
 "warnings": ["multilayer"], "unknowns": ["inner layers"]}
```'''


class Proposals(unittest.TestCase):
    def test_parse_downgrades_and_drops(self):
        p = project(); r = proposals.parse(ANSWER, p)
        conns = [d for k, d in r['items'] if k == 'connection']
        self.assertEqual([(d['a'], d['b'], d['state']) for d in conns], [('U1:2', 'R1:2', 'inferred'), ('U1:3', 'R1:2', 'visual')])
        self.assertTrue(any('verified' in w for w in r['warnings']))
        self.assertTrue(any('U1:9' in x for x in r['dropped'])); self.assertTrue(any('already recorded' in x for x in r['dropped']))
        self.assertTrue(any('Q7' in x for x in r['dropped']))
        self.assertEqual([d['ref'] for k, d in r['items'] if k == 'identification'], ['U1'])
        self.assertEqual(sum(1 for k, _ in r['items'] if k == 'check'), 1)
        self.assertEqual(proposals.parse('no json here', p)['items'], [])

    def test_accept_creates_unverified_ai_records_only(self):
        p = project(); before = core.graph(p)
        res = proposals.record(p, ANSWER, 'local Ollama', 'pcb-engineer')
        self.assertEqual(len(p['proposals']), 4); self.assertEqual(p['ai_reviews'][-1]['parse']['items'], 4)
        self.assertEqual(core.graph(p), before)  # recording proposals changes nothing
        for pid in res['ids']:
            core.decide_proposal(p, pid, True, 'plausible')
        new = [e for e in p['connections'] if e['source'] == 'ai']
        self.assertEqual({e['state'] for e in new}, {'inferred', 'visual'})
        self.assertEqual(core.graph(p), before)  # still nothing verified
        self.assertEqual(p['parts']['U1']['identification']['status'], 'candidate')
        self.assertEqual(p['parts']['U1']['identification']['source'], 'ai')
        self.assertRaises(ValueError, core.decide_proposal, p, res['ids'][0], False)
        q = core.validate(json.loads(json.dumps(p)))
        self.assertEqual(len(q['proposals']), 4)
        bad = json.loads(json.dumps(p)); bad['proposals'][0]['data']['state'] = 'electrical'
        self.assertRaises(ValueError, core.validate, bad)
        self.assertRaises(ValueError, core.add_proposal, p, 'connection', {'a': 'U1:1', 'b': 'R1:2', 'state': 'electrical'}, {})

    def test_reject_records_note(self):
        p = project(); pid = proposals.record(p, ANSWER, 'agent')['ids'][0]
        core.decide_proposal(p, pid, False, 'trace goes to via, not R1')
        self.assertEqual(core.find_proposal(p, pid)['status'], 'rejected')
        self.assertEqual(p['audit'][-1]['action'], 'proposal_rejected')

    def test_v5_project_migrates(self):
        d = json.loads((ROOT / 'tests' / 'fixtures' / 'v1_project.json').read_text(encoding='utf-8'))
        self.assertEqual(core.migrate(d)['proposals'], [])


class _Mock(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, obj):
        out = json.dumps(obj).encode(); self.send_response(200); self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(out))); self.end_headers(); self.wfile.write(out)

    def do_GET(self):
        self.server.seen.append((self.path, dict(self.headers), None))
        if self.path == '/api/version': return self._send({'version': '0.9.9'})
        if self.path == '/api/tags': return self._send({'models': [{'name': 'qwen2.5vl:7b', 'size': 6e9, 'details': {'family': 'qwen25vl', 'parameter_size': '8.3B', 'quantization_level': 'Q4_K_M'}},
                                                                   {'name': 'llama3.2:3b', 'size': 2e9, 'details': {'family': 'llama'}}]})
        self.send_response(404); self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.seen.append((self.path, dict(self.headers), body))
        if self.path.startswith('/v1/messages'):
            return self._send({'id': 'msg_1', 'type': 'message', 'role': 'assistant', 'model': body['model'], 'stop_reason': 'end_turn', 'stop_sequence': None,
                               'content': [{'type': 'text', 'text': ANSWER}], 'usage': {'input_tokens': 1000, 'output_tokens': 500}})
        if self.path == '/v1/chat/completions':
            return self._send({'model': body['model'], 'choices': [{'message': {'content': ANSWER}, 'finish_reason': 'stop'}], 'usage': {'prompt_tokens': 900, 'completion_tokens': 100}})
        if ':generateContent' in self.path:
            return self._send({'candidates': [{'content': {'parts': [{'text': ANSWER}]}, 'finishReason': 'STOP'}], 'usageMetadata': {'promptTokenCount': 800, 'candidatesTokenCount': 50, 'thoughtsTokenCount': 25}})
        if self.path == '/api/pull':
            return self._send({'status': 'success'})
        self.send_response(404); self.end_headers()


class MockServer(unittest.TestCase):
    def setUp(self):
        self.srv = HTTPServer(('127.0.0.1', 0), _Mock); self.srv.seen = []
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.srv.server_port}'
        self.tmp = tempfile.TemporaryDirectory()
        os.environ['PCB_STUDIO_CLOUD_CONFIG'] = str(Path(self.tmp.name) / 'cloud.json')
        for k in ('ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'GEMINI_API_KEY'):
            os.environ.pop(k, None)

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.tmp.cleanup(); os.environ.pop('PCB_STUDIO_CLOUD_CONFIG', None)


class LocalManager(MockServer):
    def test_status_lists_models_and_flags_vision(self):
        st = ai.local_status(self.url)
        self.assertTrue(st['running']); self.assertEqual(st['version'], '0.9.9')
        self.assertEqual([m['name'] for m in st['models']], ['llama3.2:3b', 'qwen2.5vl:7b'])
        self.assertEqual([m['vision'] for m in st['models']], [False, True])
        self.assertEqual(ai.pull_model('qwen2.5vl:7b', self.url), 'success')
        self.assertRaises(ValueError, ai.pull_model, 'bad name; rm', self.url)

    def test_not_running(self):
        self.srv.shutdown(); self.srv.server_close()
        self.srv = HTTPServer(('127.0.0.1', 0), _Mock); threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        st = ai.local_status('http://127.0.0.1:9', timeout=1)
        self.assertFalse(st['running']); self.assertEqual(st['models'], [])
        self.assertRaises(ValueError, ai.local_status, 'http://10.0.0.1:11434')


class Cloud(MockServer):  # anthropic SDK test skips if the optional SDK is absent
    def settings(self, cap=1.0):
        s = cloud.load_settings(); s['monthly_cap_usd'] = cap
        s['providers']['openai'].update(model='test-model', price_in=1.0, price_out=4.0)
        s['providers']['gemini'].update(model='gem/test', price_in=0.5, price_out=2.0)
        cloud.save_settings(s); return s

    def test_preview_is_minimised_and_bound_to_content(self):
        p = project(); s = self.settings()
        pv = cloud.build_preview('anthropic', 'check U1', p, settings=s)
        for secret in ('Secret customer board', 'ACME', 'audit'):
            self.assertNotIn(secret, pv['user'])
        self.assertIn('"U1"', pv['user']); self.assertEqual(pv['model'], 'claude-opus-5-5'); self.assertTrue(pv['fallbacks'])
        self.assertGreater(pv['max_cost_usd'], 16000 * 20 / 1e6)
        self.assertNotEqual(pv['digest'], cloud.build_preview('anthropic', 'check U2', p, settings=s)['digest'])
        img = ROOT / 'examples' / 'demo_board' / 'front.png'
        pv2 = cloud.build_preview('anthropic', 'check U1', p, [img], settings=s)
        self.assertEqual(pv2['images'][0]['name'], 'front.png'); self.assertNotEqual(pv2['digest'], pv['digest'])
        self.assertIn('front.png', cloud.preview_text(pv2))
        s['providers']['openai']['model'] = ''
        self.assertRaises(ValueError, cloud.build_preview, 'openai', 'q', p, settings=s)
        s['providers']['openai'].update(model='m', price_in=None)
        self.assertRaises(ValueError, cloud.build_preview, 'openai', 'q', p, settings=s)

    def test_consent_and_cap_enforced_before_any_request(self):
        p = project(); s = self.settings(cap=0)
        pv = cloud.build_preview('openai', 'q', p, settings=s)
        self.assertRaises(PermissionError, cloud.send, pv, 'wrong', {'openai': 'k'}, s, _test_base=self.url)
        self.assertRaises(PermissionError, cloud.send, pv, pv['digest'], {'openai': 'k'}, s, _test_base=self.url)  # cap 0 = disabled
        s['monthly_cap_usd'] = pv['max_cost_usd'] / 2
        self.assertRaises(PermissionError, cloud.send, pv, pv['digest'], {'openai': 'k'}, s, _test_base=self.url)
        self.assertEqual(self.srv.seen, [])
        self.assertRaises(ValueError, cloud.send, pv, pv['digest'], {'openai': 'k'}, dict(s, monthly_cap_usd=5), _test_base='https://evil.example')

    @unittest.skipUnless(cloud._have_sdk(), 'anthropic SDK not installed (requirements-cloud.txt)')
    def test_anthropic_request_via_sdk(self):
        p = project(); s = self.settings()
        pv = cloud.build_preview('anthropic', 'check U1', p, settings=s)
        res = cloud.send(pv, pv['digest'], {'anthropic': 'sk-test-key'}, s, _test_base=self.url)
        path, headers, body = self.srv.seen[0]
        self.assertTrue(path.startswith('/v1/messages'))
        h = {k.lower(): v for k, v in headers.items()}
        self.assertEqual(h['x-api-key'], 'sk-test-key'); self.assertIn('server-side-fallback-2026-07-01', h.get('anthropic-beta', ''))
        self.assertEqual(body['fallbacks'], 'default'); self.assertEqual(body['output_config'], {'effort': 'high'})
        self.assertEqual(body['model'], 'claude-opus-5-5'); self.assertNotIn('thinking', body)
        self.assertIn('not an electrical continuity sensor', body['system'])
        self.assertAlmostEqual(res['cost_usd'], (1000 * 4 + 500 * 20) / 1e6)
        saved = cloud.config_path().read_text(encoding='utf-8')
        self.assertNotIn('sk-test-key', saved); self.assertIn(pv['digest'], saved)
        self.assertAlmostEqual(cloud.spent_this_month(cloud.load_settings()), res['cost_usd'])
        r = proposals.record(p, res['text'], res['label'], res['model'], 'cloud')
        self.assertEqual(len(r['ids']), 4)
        self.assertEqual(core.graph(p), {})

    def test_openai_and_gemini_requests(self):
        p = project(); s = self.settings()
        pv = cloud.build_preview('openai', 'q', p, [ROOT / 'examples' / 'demo_board' / 'back.png'], settings=s)
        res = cloud.send(pv, pv['digest'], {'openai': 'oa-key'}, s, _test_base=self.url)
        path, headers, body = self.srv.seen[-1]
        self.assertEqual(path, '/v1/chat/completions'); self.assertEqual(headers['Authorization'], 'Bearer oa-key')
        self.assertTrue(body['messages'][1]['content'][1]['image_url']['url'].startswith('data:image/jpeg;base64,'))
        self.assertAlmostEqual(res['cost_usd'], (900 * 1 + 100 * 4) / 1e6)
        pv = cloud.build_preview('gemini', 'q', p, settings=s)
        res = cloud.send(pv, pv['digest'], {'gemini': 'g-key'}, s, _test_base=self.url)
        path, headers, body = self.srv.seen[-1]
        self.assertEqual(path, '/v1beta/models/gem%2Ftest:generateContent'); self.assertEqual({k.lower(): v for k, v in headers.items()}['x-goog-api-key'], 'g-key')
        self.assertAlmostEqual(res['cost_usd'], (800 * 0.5 + 75 * 2) / 1e6)
        self.assertIn('ACME', p['notes']); self.assertNotIn('ACME', json.dumps(body))

    def test_credentials_never_on_disk(self):
        self.assertEqual(cloud.get_key('openai', {'openai': 's'}), ('s', 'session only'))
        os.environ['OPENAI_API_KEY'] = 'envkey'
        try:
            self.assertEqual(cloud.get_key('openai')[1], 'environment variable OPENAI_API_KEY')
        finally:
            os.environ.pop('OPENAI_API_KEY')
        if cloud.keyring_backend() is None:
            self.assertRaises(RuntimeError, cloud.store_key, 'openai', 'x')
        s = cloud.load_settings(); s['providers']['openai']['model'] = 'sk-ant-abc'
        self.assertRaises(ValueError, cloud.save_settings, s)


if __name__ == '__main__':
    unittest.main()
