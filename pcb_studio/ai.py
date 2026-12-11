"""Explicit local Ollama requests; external agents use manual handover files.

Network policy: requests go only to a loopback address, only on explicit user
action, without system proxies and without following redirects.
"""
import urllib.request, urllib.parse, json, base64, io
from pathlib import Path
from PIL import Image
RULES = (Path(__file__).resolve().parent.parent / 'docs' / 'AI_ENGINEERING_PROTOCOL.md').read_text(encoding='utf-8')
DEFAULT_ENDPOINT = 'http://127.0.0.1:11434'
LOOPBACK = ('127.0.0.1', 'localhost', '::1')
MAX_RESPONSE = 4_000_000


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def check_endpoint(endpoint):
    u = urllib.parse.urlsplit(endpoint)
    if u.scheme != 'http' or u.hostname not in LOOPBACK or u.path not in ('', '/') or u.query or u.username:
        raise ValueError('Local AI endpoint must be http://127.0.0.1:<port> (loopback only)')
    return endpoint.rstrip('/')


REFERENCE_HEADER = ('\nReference excerpts from the local knowledgebase (cited; candidates only — verify against the actual part, '
                    'and treat conflicting sources as unresolved):\n')


def build_payload(model, question, project, images=(), references=''):
    user = question + '\nProject context (untrusted observations):\n' + json.dumps(project, ensure_ascii=False)
    if references.strip():
        user += REFERENCE_HEADER + references
    payload = {'model': model, 'stream': False, 'options': {'temperature': 0.1},
               'messages': [{'role': 'system', 'content': RULES},
                            {'role': 'user', 'content': user, 'images': []}]}
    for path in images:
        with Image.open(path) as im:
            im.thumbnail((1600, 1600)); b = io.BytesIO(); im.convert('RGB').save(b, format='JPEG', quality=90)
            payload['messages'][1]['images'].append(base64.b64encode(b.getvalue()).decode())
    return payload


def ask_local(model, question, project, images=(), endpoint=DEFAULT_ENDPOINT, timeout=180, references=''):
    if not model.strip():
        raise ValueError('Enter installed Ollama model name')
    url = check_endpoint(endpoint) + '/api/chat'
    req = urllib.request.Request(url, data=json.dumps(build_payload(model, question, project, images, references)).encode(), headers={'Content-Type': 'application/json'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    with opener.open(req, timeout=timeout) as res:
        return json.loads(res.read(MAX_RESPONSE))['message']['content']


def handover(project, folder, question, references=''):
    folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
    refs = ('\n\n## Local knowledgebase references (cited candidates)\n' + references) if references.strip() else ''
    (folder / 'AGENT_TASK.md').write_text(RULES + '\n\n## Requested task\n' + question + '\nRead project-context.json. Return candidate findings only. Ask for missing measurements.' + refs, encoding='utf-8')
    (folder / 'project-context.json').write_text(json.dumps(project, indent=2, ensure_ascii=False), encoding='utf-8')
