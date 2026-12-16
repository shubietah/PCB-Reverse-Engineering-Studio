"""Local-only web UI (M9). Serves the browser front end and a versioned JSON API over the same core.

Security model (see docs/WEB.md):
- binds to a loopback address only; any other host is refused;
- every API call needs the per-launch token (X-PCB-Token header), which is only printed / opened locally;
- Host and Origin headers must name the loopback address (blocks DNS rebinding and cross-site requests);
- request bodies are JSON, bounded to MAX_BODY bytes; only whitelisted core actions can run;
- writes use optimistic concurrency (the project file's SHA-256 as revision) so the desktop app and the
  browser cannot silently overwrite each other; saves stay atomic and audited through core.
No data leaves the machine: the page loads no external resources (strict Content-Security-Policy).
"""
import hmac, ipaddress, json, mimetypes, re, secrets, threading, webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, unquote

from . import __version__, core, analysis, report, proposals, verification

API = 'v1'
MAX_BODY = 1024 * 1024
UI_DIR = Path(__file__).resolve().parent / 'webui'
ID_RE = re.compile(r'^(_|[A-Za-z0-9][A-Za-z0-9 ._-]{0,99})$')
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
REPORT_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message); self.status = status; self.message = message


def is_loopback(host):
    if host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


# --- actions: the only mutations the web UI can make ------------------------------------------
# Each maps JSON args onto an existing core function, so every rule of the desktop app applies
# unchanged (evidence required, AI/import never created verified, unpowered-only readings, ...).

def _s(a, k, default=None, required=True):
    """A required scalar argument. Browsers send JSON: objects and lists are refused instead of being str()-ed."""
    v = a.get(k, default)
    if v is None and required:
        raise ApiError(400, f'missing argument: {k}')
    if isinstance(v, (dict, list)):
        raise ApiError(400, f'argument {k} must be a string or number')
    return v


def _ids(a, k):
    v = a.get(k) or []
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v) or len(v) > 50:
        raise ApiError(400, f'{k} must be a list of ids')
    return tuple(v)


def _bool(a, k):
    v = a.get(k, False)
    if not isinstance(v, bool):
        raise ApiError(400, f'{k} must be true or false')
    return v


ACTIONS = {
    'add_connection': (('a', 'b', 'state', 'evidence'),
                       lambda p, a: core.add_connection(p, _s(a, 'a'), _s(a, 'b'), _s(a, 'state'), _s(a, 'evidence'), source='manual')),
    'set_connection_state': (('id', 'state', 'evidence', 'measurement_ids?', 'reviewer?', 'evidence_type?', 'reference?', 'exception?', 'path_inspected?'),
                             lambda p, a: core.set_connection_state(p, _s(a, 'id'), _s(a, 'state'), _s(a, 'evidence'), _ids(a, 'measurement_ids'),
                                                                    reviewer=str(_s(a, 'reviewer', '')), evidence_type=_s(a, 'evidence_type', required=False),
                                                                    reference=str(_s(a, 'reference', '')), exception=str(_s(a, 'exception', '')),
                                                                    path_inspected=_bool(a, 'path_inspected'))),
    'retract_measurement': (('id', 'reason'), lambda p, a: core.retract_measurement(p, _s(a, 'id'), str(_s(a, 'reason')))),
    'delete_connection': (('id',), lambda p, a: core.delete_connection(p, _s(a, 'id'))),
    'add_measurement': (('a', 'b', 'mode', 'value', 'unit', 'conditions', 'power_state', 'instrument?'),
                        lambda p, a: core.add_measurement(p, _s(a, 'a'), _s(a, 'b'), _s(a, 'mode'), float(_s(a, 'value')), _s(a, 'unit'),
                                                          _s(a, 'conditions'), _s(a, 'power_state'), a.get('instrument', ''), source='manual')),
    'decide_proposal': (('id', 'accept', 'note?'),
                        lambda p, a: core.decide_proposal(p, _s(a, 'id'), _bool(a, 'accept'), str(_s(a, 'note', '')))),
    'add_part': (('ref', 'kind', 'mark', 'side', 'x', 'y', 'pins'),
                 lambda p, a: core.add_part(p, _s(a, 'ref'), _s(a, 'kind'), _s(a, 'mark'), _s(a, 'side'), float(_s(a, 'x')), float(_s(a, 'y')),
                                            [str(x) for x in _s(a, 'pins')])),
    'move_part': (('ref', 'x', 'y'), lambda p, a: core.move_part(p, _s(a, 'ref'), float(_s(a, 'x')), float(_s(a, 'y')))),
    'set_notes': (('notes',), lambda p, a: _set_notes(p, _s(a, 'notes'))),
}


def _set_notes(p, text):
    text = str(text)
    if len(text) > 100_000:
        raise ApiError(400, 'notes too long')
    p['notes'] = text
    core.log(p, 'set_notes', f'{len(text)} characters (web)')


# --- workspace ------------------------------------------------------------------------------------

class Workspace:
    """Projects the server may touch: the folder itself (id "_") if it is a project, else its sub-folders."""

    def __init__(self, folder):
        self.root = Path(folder).resolve()
        if not self.root.is_dir():
            raise ValueError(f'not a folder: {self.root}')
        self.lock = threading.Lock()

    def projects(self):
        if (self.root / 'project.json').is_file():
            return {'_': self.root}
        return {d.name: d for d in sorted(self.root.iterdir()) if d.is_dir() and ID_RE.match(d.name) and (d / 'project.json').is_file()}

    def folder(self, pid):
        pid = unquote(pid)
        f = self.projects().get(pid) if ID_RE.match(pid) else None
        if f is None:
            raise ApiError(404, 'unknown project')
        return f

    def state(self, pid):
        f = self.folder(pid)
        p, rev = core.load_with_revision(f)  # read under the project lock: project and revision always match
        return f, p, rev


def overlay(p):
    """Points and lines per side in normalised photo coordinates, mapped across sides through the registration."""
    def mp(from_side, side, xy):
        try:
            return core.map_point(p, from_side, side, xy)
        except ValueError:  # no registration or unknown photo size: not drawn on the other side
            return None

    def pos(ref, pin, side):
        c = p['parts'][ref]
        return mp(c['side'], side, c['pins'].get(pin) or [c['x'], c['y']])
    out = {}
    for side in core.SIDES:
        try:
            size = list(core.image_size(p, side))
        except ValueError:
            size = None
        parts = []
        for ref, c in p['parts'].items():
            xy = mp(c['side'], side, [c['x'], c['y']])
            if xy:
                parts.append({'ref': ref, 'x': xy[0], 'y': xy[1], 'own_side': c['side'] == side, 'label': c['mark'] or c['kind']})
        lines = []
        for e in p['connections']:
            (ra, pa), (rb, pb) = e['a'].split(':', 1), e['b'].split(':', 1)
            a, b = pos(ra, pa, side), pos(rb, pb, side)
            if a and b:
                lines.append({'id': e['id'], 'state': 'quarantined' if e['state'] == 'electrical' and e.get('quarantine') else e['state'], 'x1': a[0], 'y1': a[1], 'x2': b[0], 'y2': b[1]})
        out[side] = {'parts': parts, 'lines': lines, 'has_image': bool(p['images'].get(side)), 'size': size}
    return out


def project_view(pid, folder, p, rev):
    try:
        nets, contradiction = core.graph(p), None
    except ValueError as e:
        nets, contradiction = {}, str(e)
    return {'id': pid, 'rev': rev, 'name': p['name'], 'schema': p['version'],
            'parts': p['parts'], 'connections': [dict(e, label=core.state_label(e)) for e in p['connections']], 'measurements': p['measurements'],
            'proposals': [dict(pr, description=proposals.describe(pr), evidence=pr['data'].get('evidence') or pr['data'].get('reason') or '') for pr in p['proposals']], 'diagnosis': p['diagnosis'], 'notes': p['notes'],
            'endpoints': core.endpoints(p), 'nets': nets, 'contradiction': contradiction,
            'unresolved': [a for a in core.endpoints(p) if a not in {x for v in nets.values() for x in v}],
            'queue': core.verification_queue(p), 'overlay': overlay(p),
            'images_changed': core.verify_images(p, folder), 'audit_tail': p['audit'][-30:]}


def api_schema():
    return {'api': API, 'version': __version__, 'schema': core.SCHEMA_VERSION,
            'states': {s: core.STATE_LABELS[s] for s in core.STATES}, 'quarantined': core.QUARANTINE_LABEL,
            'verification_policy': {'policy': verification.POLICY, 'direct_max_ohm': verification.DIRECT_MAX_OHMS,
                                    'exception_max_ohm': verification.EXCEPTION_MAX_OHMS, 'evidence_types': verification.EVIDENCE_TYPES}, 'measurement_modes': core.MEASUREMENT_MODES,
            'power_states': core.POWER_STATES, 'sides': core.SIDES,
            'actions': {k: list(v[0]) for k, v in ACTIONS.items()},
            'endpoints': ['GET /api/v1/info', 'GET /api/v1/projects', 'GET /api/v1/projects/{id}',
                          'GET /api/v1/projects/{id}/image/{side}', 'GET /api/v1/projects/{id}/analysis',
                          'GET /api/v1/projects/{id}/report', 'POST /api/v1/projects/{id}/action {rev, action, args}',
                          'POST /api/v1/projects/{id}/export {overwrite}'],
            'rules': ['Only electrical (verified) records that meet the verification policy form nets.',
                      'Verifying needs linked unpowered readings or a documented source, a reviewer and a path-inspection confirmation.', 'Web actions are recorded with source "manual".',
                      'AI proposals are accepted only as unverified candidates.',
                      'Writes need the current rev; a stale rev returns 409 and changes nothing.']}


# --- HTTP -----------------------------------------------------------------------------------------

def make_handler(ws, token, port_ref):
    class Handler(BaseHTTPRequestHandler):
        server_version = 'PCBStudioLocal'
        sys_version = ''

        def log_message(self, fmt, *args):  # no request logging: paths can carry project names
            pass

        # -- helpers
        def _send(self, status, body, ctype='application/json; charset=utf-8', csp=CSP, extra=()):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False)
            if isinstance(body, str):
                body = body.encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Content-Security-Policy', csp)
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def _check_host(self):
            port = port_ref[0]
            allowed = {f'127.0.0.1:{port}', f'localhost:{port}', f'[::1]:{port}'}
            if self.headers.get('Host', '') not in allowed:
                raise ApiError(421, 'requests must address the local server directly')
            origin = self.headers.get('Origin')
            if origin and urlsplit(origin).netloc not in allowed:
                raise ApiError(403, 'cross-origin request refused')

        def _check_token(self):
            if not hmac.compare_digest(self.headers.get('X-PCB-Token', ''), token):
                raise ApiError(401, 'missing or wrong session token; open the link printed when the server started')

        def _body(self):
            if 'application/json' not in self.headers.get('Content-Type', ''):
                raise ApiError(415, 'JSON body required')
            try:
                n = int(self.headers.get('Content-Length', ''))
            except ValueError:
                raise ApiError(411, 'Content-Length required')
            if n < 0 or n > MAX_BODY:
                self.close_connection = True  # the unread body must not be parsed as another request
                raise ApiError(413, 'request body too large')
            try:
                data = json.loads(self.rfile.read(n) or b'{}')
            except (ValueError, UnicodeDecodeError):
                raise ApiError(400, 'invalid JSON')
            if not isinstance(data, dict):
                raise ApiError(400, 'JSON object required')
            return data

        def _dispatch(self, method):
            try:
                self._check_host()
                path = urlsplit(self.path).path
                if method == 'GET' and not path.startswith('/api/'):
                    return self._static(path)
                if not path.startswith(f'/api/{API}/'):
                    raise ApiError(404, 'not found')
                self._check_token()
                parts = [x for x in path[len(f'/api/{API}/'):].split('/') if x]
                return self._api(method, parts)
            except ApiError as e:
                self._send(e.status, {'error': e.message})
            except FileExistsError as e:
                self._send(409, {'error': str(e), 'needs_overwrite': True})
            except (ValueError, KeyError, TypeError) as e:
                self._send(400, {'error': str(e).strip("'") or e.__class__.__name__})
            except Exception as e:  # pragma: no cover - last resort, never leak a traceback
                self._send(500, {'error': f'internal error ({e.__class__.__name__})'})

        def do_GET(self):
            self._dispatch('GET')

        def do_POST(self):
            self._dispatch('POST')

        def do_PUT(self):
            self._send(405, {'error': 'method not allowed'})
        do_DELETE = do_PATCH = do_PUT

        def _static(self, path):
            name = {'/': 'index.html'}.get(path, path.lstrip('/'))
            f = (UI_DIR / name).resolve()
            if f.parent != UI_DIR or not f.is_file():
                raise ApiError(404, 'not found')
            ctype = mimetypes.guess_type(f.name)[0] or 'application/octet-stream'
            if ctype.startswith('text/') or ctype.endswith('javascript'):
                ctype += '; charset=utf-8'
            self._send(200, f.read_bytes(), ctype)

        def _api(self, method, parts):
            if method == 'GET' and parts == ['info']:
                return self._send(200, api_schema())
            if method == 'GET' and parts == ['projects']:
                out = []
                for pid, f in ws.projects().items():
                    try:
                        p = core.load(f)
                        out.append({'id': pid, 'name': p['name'], 'parts': len(p['parts']), 'connections': len(p['connections'])})
                    except Exception as e:
                        out.append({'id': pid, 'name': pid, 'error': str(e)})
                return self._send(200, {'workspace': ws.root.name, 'projects': out})
            if len(parts) < 2 or parts[0] != 'projects':
                raise ApiError(404, 'not found')
            pid, rest = parts[1], parts[2:]
            if method == 'GET' and not rest:
                f, p, rev = ws.state(pid)
                return self._send(200, project_view(pid, f, p, rev))
            if method == 'GET' and len(rest) == 2 and rest[0] == 'image' and rest[1] in core.SIDES:
                f, p, _ = ws.state(pid)
                name = p['images'].get(rest[1])
                img = (f / name).resolve() if name else None
                if not img or img.parent != f or not img.is_file():
                    raise ApiError(404, 'no photo for this side')
                ctype = mimetypes.guess_type(img.name)[0] or ''
                if not ctype.startswith('image/') or ctype == 'image/svg+xml':
                    raise ApiError(415, 'unsupported image type')
                return self._send(200, img.read_bytes(), ctype)
            if method == 'GET' and rest == ['analysis']:
                _, p, _ = ws.state(pid)
                a = analysis.analyse(p)
                return self._send(200, {'analysis': a, 'summary': analysis.summary_text(a)})
            if method == 'GET' and rest == ['report']:
                _, p, _ = ws.state(pid)
                return self._send(200, report.build(p)[0], 'text/html; charset=utf-8', csp=REPORT_CSP)
            if method == 'POST' and rest == ['action']:
                data = self._body()
                name, args = data.get('action'), data.get('args') or {}
                if name not in ACTIONS:
                    raise ApiError(400, f'unknown action: {name}')
                if not isinstance(args, dict):
                    raise ApiError(400, 'args must be an object')
                with ws.lock:
                    f, p, rev = ws.state(pid)
                    if data.get('rev') != rev:
                        raise ApiError(409, 'the project changed on disk (another window or the desktop app); reload and try again')
                    result = ACTIONS[name][1](p, args)
                    core.log(p, 'web_action', name)
                    try:  # compare-and-swap under the OS-level project lock shared with the desktop app
                        core.save(p, f, expected_revision=rev)
                    except core.RevisionConflict:
                        raise ApiError(409, 'the project changed on disk (another window or the desktop app); reload and try again')
                    f, p, rev = ws.state(pid)
                return self._send(200, {'result': result, 'project': project_view(pid, f, p, rev)})
            if method == 'POST' and rest == ['export']:
                data = self._body()
                if 'rev' in data and data['rev'] is not None and not isinstance(data['rev'], str):
                    raise ApiError(400, 'rev must be a string')
                with ws.lock:
                    f, p, rev = ws.state(pid)
                    if data.get('rev') and data['rev'] != rev:
                        raise ApiError(409, 'the project changed on disk since this page loaded it; reload before exporting')
                    out = f / 'exports'
                    summary = core.export(p, out, overwrite=bool(data.get('overwrite')), revision=rev)
                return self._send(200, {'folder': str(out), 'files': list(core.EXPORT_FILES), 'revision': rev,
                                        'audit_ok': getattr(summary, 'audit_ok', None)})
            raise ApiError(404, 'not found')

    return Handler


class LocalServer:
    """Owns the HTTP server; start() returns the launch URL (token in the fragment, never sent over HTTP)."""

    def __init__(self, folder, host='127.0.0.1', port=0, token=None):
        if not is_loopback(host):
            raise ValueError('The web UI only listens on this computer (127.0.0.1, ::1 or localhost). '
                             'Remote or shared hosting is not supported.')
        self.ws = Workspace(folder)
        self.token = token or secrets.token_urlsafe(32)
        self._port = [0]
        cls = ThreadingHTTPServer
        if ':' in host:
            import socket
            cls = type('V6Server', (ThreadingHTTPServer,), {'address_family': socket.AF_INET6})
        self.httpd = cls((host, port), make_handler(self.ws, self.token, self._port))
        self._port[0] = self.httpd.server_address[1]
        self.host = host
        self.thread = None

    @property
    def port(self):
        return self._port[0]

    @property
    def url(self):
        h = '[::1]' if ':' in self.host else ('127.0.0.1' if self.host != 'localhost' else 'localhost')
        return f'http://{h}:{self.port}/#token={self.token}'

    def start(self):
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self.url

    def stop(self):
        self.httpd.shutdown(); self.httpd.server_close()


TOKEN_ENV = 'PCB_STUDIO_WEB_TOKEN'


def spawn(folder, timeout=20):
    """Start the web UI in a child process (used by the desktop app). Returns (process, folder, url)."""
    import os, socket, subprocess, sys, time
    with socket.socket() as sk:
        sk.bind(('127.0.0.1', 0)); port = sk.getsockname()[1]
    token = secrets.token_urlsafe(32)
    cmd = [sys.executable] + ([] if getattr(sys, 'frozen', False) else ['-m', 'pcb_studio'])
    cmd += ['--web', str(folder), '--port', str(port), '--no-browser']
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    proc = subprocess.Popen(cmd, env={**os.environ, TOKEN_ENV: token}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=flags)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f'web UI process exited with code {proc.returncode}')
        try:
            socket.create_connection(('127.0.0.1', port), timeout=0.5).close()
            return proc, Path(folder).resolve(), f'http://127.0.0.1:{port}/#token={token}'
        except OSError:
            time.sleep(0.15)
    proc.kill()
    raise RuntimeError('web UI did not start in time')


def serve(folder, host='127.0.0.1', port=0, open_browser=True):
    import os, sys
    s = LocalServer(folder, host, port, token=os.environ.pop(TOKEN_ENV, None) or None)
    url = s.url
    if sys.stdout:  # the windowed Windows build has no console
        print(f'PCB Studio web UI for {s.ws.root} — local only. Open:\n  {url}\nPress Ctrl+C to stop.', flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        s.httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        s.httpd.server_close()
    return 0
