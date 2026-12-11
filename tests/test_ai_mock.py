"""Local AI adapter tests against a mocked loopback Ollama server (no real model)."""
import json, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pcb_studio import ai, core


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.seen.append((self.path, body))
        if self.server.redirect:
            self.send_response(302); self.send_header('Location', 'http://example.invalid/'); self.end_headers(); return
        out = json.dumps({'message': {'content': '{"summary":"mock","candidate_connections":[]}'}}).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(out))); self.end_headers(); self.wfile.write(out)


class MockOllama(unittest.TestCase):
    def setUp(self):
        self.srv = HTTPServer(('127.0.0.1', 0), _Handler); self.srv.seen = []; self.srv.redirect = False
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.srv.server_port}'
        self.p = core.new_project('AI'); core.add_part(self.p, 'U1', 'ic', '', 'front', .5, .5, ['1', '2'])

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close()

    def test_request_contains_protocol_and_project(self):
        out = ai.ask_local('pcb-engineer', 'check U1', self.p, endpoint=self.url, timeout=5)
        self.assertIn('mock', out)
        path, body = self.srv.seen[0]
        self.assertEqual(path, '/api/chat')
        self.assertIn('not an electrical continuity sensor', body['messages'][0]['content'])
        self.assertIn('untrusted', body['messages'][1]['content'])
        self.assertEqual(self.p['connections'], [])  # AI output never modifies the graph

    def test_redirect_not_followed(self):
        self.srv.redirect = True
        with self.assertRaises(Exception):
            ai.ask_local('m', 'q', self.p, endpoint=self.url, timeout=5)
        self.assertEqual(len(self.srv.seen), 1)

    def test_non_loopback_refused(self):
        for bad in ['http://192.168.1.5:11434', 'https://127.0.0.1:11434', 'http://api.example.com', 'http://127.0.0.1:1/x']:
            self.assertRaises(ValueError, ai.check_endpoint, bad)


if __name__ == '__main__':
    unittest.main()
