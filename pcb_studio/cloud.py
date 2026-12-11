"""Optional cloud AI adapters (Anthropic Claude, OpenAI, Google Gemini). Off by default.

Rules enforced here, not just in the GUI:
- Nothing is sent without a preview. build_preview() returns the exact text,
  the list of images (name, size, SHA-256) and a worst-case cost; send()
  refuses unless the caller passes back that preview's digest, so a changed
  question, project or image set needs a new consent.
- A monthly spending cap must be set (default 0 = cloud disabled). The worst
  case (estimated input + the full output allowance at the configured prices)
  must fit in what is left of the cap.
- API keys are kept in the OS credential store (Windows Credential Manager,
  macOS Keychain, Secret Service/KWallet on Linux) through the optional
  "keyring" package, or read from the provider's environment variable, or held
  for the session only. They are never written to the project, the settings
  file, the ledger or the audit trail.
- The project is minimised before sending: no project name, notes, audit
  trail, file names, hashes or previous AI answers. Photos are only included
  when the user ticks that option, and are downscaled JPEG copies.
- Fixed HTTPS hosts; redirects are refused. Answers come back as proposals
  (see proposals.py); nothing is applied to the evidence graph automatically.
"""
import base64, datetime, hashlib, io, json, math, os, urllib.parse, urllib.request
from pathlib import Path
from PIL import Image
from . import ai

KEYRING_SERVICE = 'pcb-reverse-engineering-studio'
MAX_RESPONSE = 4_000_000
IMAGE_MAX_SIDE = 1568
IMAGE_TOKENS = 1600          # conservative per-image allowance for the estimate
CHARS_PER_TOKEN = 3          # conservative (real ratio is usually ~3.5-4 for English/JSON)

PROVIDERS = {
    'anthropic': {'label': 'Anthropic Claude', 'host': 'https://api.anthropic.com', 'env': 'ANTHROPIC_API_KEY',
                  'model': 'claude-opus-5-5', 'price_in': 4.0, 'price_out': 20.0,
                  'price_note': 'Default prices are Anthropic list prices for claude-opus-5-5 (USD per million tokens, November 2026). Check current pricing.',
                  'keys_url': 'https://platform.claude.com/settings/keys', 'sdk': 'anthropic'},
    'openai': {'label': 'OpenAI', 'host': 'https://api.openai.com', 'env': 'OPENAI_API_KEY', 'model': '', 'price_in': None, 'price_out': None,
               'price_note': 'Enter the model name and its current prices from https://openai.com/api/pricing/.',
               'keys_url': 'https://platform.openai.com/api-keys', 'sdk': None},
    'gemini': {'label': 'Google Gemini', 'host': 'https://generativelanguage.googleapis.com', 'env': 'GEMINI_API_KEY', 'model': '', 'price_in': None, 'price_out': None,
               'price_note': 'Enter the model name and its current prices from https://ai.google.dev/gemini-api/docs/pricing.',
               'keys_url': 'https://aistudio.google.com/apikey', 'sdk': None},
}
# Claude models that take output_config.effort, and that accept server-side refusal fallbacks.
CLAUDE_EFFORT = {'claude-opus-5-5', 'claude-opus-5', 'claude-sonnet-5-5', 'claude-sonnet-5', 'claude-haiku-5-5',
                 'claude-fable-5-2', 'claude-fable-5-1', 'claude-fable-5', 'claude-opus-4-8', 'claude-opus-4-7', 'claude-opus-4-6', 'claude-sonnet-4-6'}
CLAUDE_FALLBACK = {'claude-opus-5-5', 'claude-opus-5', 'claude-sonnet-5-5', 'claude-fable-5-2', 'claude-fable-5-1'}
FALLBACK_COST_FACTOR = 1.25  # a fallback model may bill at up to ~25% higher rates; the estimate allows for it


# --- settings and ledger (no secrets) --------------------------------------

def config_path():
    env = os.environ.get('PCB_STUDIO_CLOUD_CONFIG')
    if env:
        return Path(env)
    from . import knowledge
    return Path(knowledge.default_path()).parent / 'cloud-ai.json'


def default_settings():
    return {'monthly_cap_usd': 0.0, 'fallbacks': True,
            'providers': {k: {'model': v['model'], 'price_in': v['price_in'], 'price_out': v['price_out'], 'max_output_tokens': 16000}
                          for k, v in PROVIDERS.items()},
            'ledger': []}


def load_settings():
    s = default_settings()
    p = config_path()
    if p.is_file() and p.stat().st_size < 5_000_000:
        data = json.loads(p.read_text(encoding='utf-8'))
        s['monthly_cap_usd'] = max(0.0, float(data.get('monthly_cap_usd', 0)))
        s['fallbacks'] = bool(data.get('fallbacks', True))
        for k, v in (data.get('providers') or {}).items():
            if k in s['providers']:
                s['providers'][k].update({x: v[x] for x in ('model', 'price_in', 'price_out', 'max_output_tokens') if x in v})
        s['ledger'] = list(data.get('ledger') or [])[-5000:]
    return s


def save_settings(s):
    p = config_path(); p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(s, indent=2)
    if any(m in text for m in ('sk-ant-', 'sk-proj-', 'AIza')):
        raise ValueError('Refusing to write something that looks like an API key into the settings file')
    from .core import _atomic_write
    _atomic_write(p, text)


def month_key(t=None):
    return (t or datetime.datetime.now(datetime.timezone.utc)).strftime('%Y-%m')


def spent_this_month(s):
    m = month_key()
    return round(sum(float(e.get('cost_usd') or e.get('max_cost_usd') or 0) for e in s['ledger'] if e.get('month') == m), 6)


# --- credentials -----------------------------------------------------------

def keyring_backend():
    """The OS credential store via the optional keyring package, or None."""
    try:
        import keyring
        kr = keyring.get_keyring()
    except Exception:
        return None
    mod = type(kr).__module__
    if 'fail' in mod or 'null' in mod or getattr(kr, 'priority', 1) <= 0:
        return None
    return kr


def store_key(provider, key):
    if provider not in PROVIDERS or not str(key).strip():
        raise ValueError('Provider and key required')
    if keyring_backend() is None:
        raise RuntimeError('No OS credential store is available (install the "keyring" package; on Linux a Secret Service such as '
                           'GNOME Keyring or KWallet must be running). Use the environment variable or a session-only key instead.')
    import keyring
    keyring.set_password(KEYRING_SERVICE, provider, str(key).strip())


def delete_key(provider):
    if keyring_backend() is not None:
        import keyring
        try:
            keyring.delete_password(KEYRING_SERVICE, provider)
        except Exception:
            pass


def get_key(provider, session_keys=None):
    """Return (key or None, where). Order: session, OS credential store, environment variable."""
    if session_keys and session_keys.get(provider):
        return session_keys[provider], 'session only'
    if keyring_backend() is not None:
        import keyring
        try:
            k = keyring.get_password(KEYRING_SERVICE, provider)
        except Exception:
            k = None
        if k:
            return k, 'OS credential store'
    k = os.environ.get(PROVIDERS[provider]['env'])
    if k:
        return k, f"environment variable {PROVIDERS[provider]['env']}"
    if provider == 'anthropic' and _have_sdk():
        return None, 'Anthropic SDK default sign-in (ant auth login), if configured'
    return None, 'no key'


def _have_sdk():
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


# --- preview ---------------------------------------------------------------

def minimise(p):
    """The part of the project a cloud model needs: no name, notes, audit, file names, hashes or earlier AI answers."""
    parts = {}
    for ref, c in p['parts'].items():
        ident = c.get('identification') or None
        parts[ref] = {'kind': c['kind'], 'marking': c['mark'], 'side': c['side'], 'package': c.get('package', ''), 'pins': list(c['pins']),
                      'pin_names': {k: v['name'] for k, v in (c.get('pin_names') or {}).items()},
                      'identification': {'mpn': ident['mpn'], 'status': ident['status']} if ident else None}
    return {'parts': parts,
            'connections': [{'a': e['a'], 'b': e['b'], 'state': e['state'], 'evidence': e['evidence'], 'source': e['source']} for e in p['connections']],
            'measurements': [{'a': m['a'], 'b': m['b'], 'mode': m['mode'], 'value': m['value'], 'unit': m['unit'], 'power_state': m['power_state'],
                              'conditions': m['conditions']} for m in p['measurements']]}


def _image(path):
    with Image.open(path) as im:
        im.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE)); b = io.BytesIO(); im.convert('RGB').save(b, format='JPEG', quality=88)
        data = b.getvalue()
        return {'name': Path(path).name, 'width': im.width, 'height': im.height, 'bytes': len(data),
                'sha256': hashlib.sha256(data).hexdigest(), 'b64': base64.b64encode(data).decode()}


def build_preview(provider, question, project, images=(), references='', settings=None):
    if provider not in PROVIDERS:
        raise ValueError('Unknown provider')
    s = settings or load_settings()
    cfg = s['providers'][provider]
    model = str(cfg.get('model') or '').strip()
    if not model:
        raise ValueError(f'Enter the {PROVIDERS[provider]["label"]} model name in Cloud AI settings')
    if cfg.get('price_in') is None or cfg.get('price_out') is None or float(cfg['price_in']) < 0 or float(cfg['price_out']) < 0:
        raise ValueError('Enter the model prices (USD per million input and output tokens) so the cost cap can be enforced')
    if not str(question).strip():
        raise ValueError('Enter a question')
    user = str(question).strip() + '\n\nProject context (untrusted observations, minimised):\n' + json.dumps(minimise(project), ensure_ascii=False, sort_keys=True)
    if references.strip():
        user += ai.REFERENCE_HEADER + references
    user += ('\n\nAnswer with the JSON response contract from the protocol. AI proposals are candidates only; '
             'never mark a connection electrical/verified.')
    imgs = [_image(x) for x in images]
    max_out = int(cfg.get('max_output_tokens') or 16000)
    est_in = math.ceil(len((ai.RULES + user).encode('utf-8')) / CHARS_PER_TOKEN) + IMAGE_TOKENS * len(imgs)
    fb = provider == 'anthropic' and s.get('fallbacks', True) and model in CLAUDE_FALLBACK
    max_cost = (est_in * float(cfg['price_in']) + max_out * float(cfg['price_out'])) / 1e6 * (FALLBACK_COST_FACTOR if fb else 1)
    body = {'provider': provider, 'host': PROVIDERS[provider]['host'], 'model': model, 'system': ai.RULES, 'user': user,
            'images': [{k: i[k] for k in ('name', 'width', 'height', 'bytes', 'sha256')} for i in imgs], 'max_output_tokens': max_out, 'fallbacks': fb}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
    return {**body, 'digest': digest, 'estimated_input_tokens': est_in, 'max_cost_usd': round(max_cost, 4),
            'cap_usd': s['monthly_cap_usd'], 'spent_usd': spent_this_month(s), '_images': imgs}


def preview_text(pv):
    lines = [f"Destination: {PROVIDERS[pv['provider']]['label']} ({pv['host']}), model {pv['model']}" + (' with refusal fallback' if pv['fallbacks'] else ''),
             f"Worst-case cost: ${pv['max_cost_usd']:.4f} (≈{pv['estimated_input_tokens']} input tokens + up to {pv['max_output_tokens']} output tokens). "
             f"Spent this month ${pv['spent_usd']:.4f} of ${pv['cap_usd']:.2f} cap.",
             f"Photos: {', '.join(i['name'] + ' (' + str(i['width']) + '×' + str(i['height']) + ', ' + str(i['bytes'] // 1024) + ' KB)' for i in pv['images']) or 'none'}",
             'The provider\'s own data-retention terms apply to what you send.', '',
             '--- System instructions: docs/AI_ENGINEERING_PROTOCOL.md (' + str(len(pv['system'])) + ' characters) ---', '',
             '--- Message ---', pv['user']]
    return '\n'.join(lines)


# --- sending ---------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _check_test_base(url):
    u = urllib.parse.urlsplit(url)
    if u.scheme != 'http' or u.hostname not in ai.LOOPBACK:
        raise ValueError('Test base URL must be loopback http')
    return url.rstrip('/')


def _post(url, headers, body, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json', **headers})
    opener = urllib.request.build_opener(_NoRedirect())
    with opener.open(req, timeout=timeout) as res:
        return json.loads(res.read(MAX_RESPONSE))


def _send_anthropic(pv, key, base, timeout):
    import anthropic
    kw = {'max_retries': 1, 'timeout': timeout}
    if key:
        kw['api_key'] = key
    if base:
        kw['base_url'] = base
    client = anthropic.Anthropic(**kw)
    content = [{'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': i['b64']}} for i in pv['_images']]
    content.append({'type': 'text', 'text': pv['user']})
    req = {'model': pv['model'], 'max_tokens': pv['max_output_tokens'], 'system': pv['system'], 'messages': [{'role': 'user', 'content': content}]}
    if pv['model'] in CLAUDE_EFFORT:
        req['output_config'] = {'effort': 'high'}
    if pv['fallbacks']:
        msg = client.beta.messages.create(betas=['server-side-fallback-2026-07-01'], fallbacks='default', **req)
    else:
        msg = client.messages.create(**req)
    text = ''.join(b.text for b in msg.content if b.type == 'text')
    if msg.stop_reason == 'refusal':
        text = (text + '\n\n' if text else '') + '[The model declined this request.]'
    elif msg.stop_reason == 'max_tokens':
        text += '\n\n[Answer cut off at the output limit.]'
    u = msg.usage
    return text, {'input_tokens': u.input_tokens + (getattr(u, 'cache_creation_input_tokens', 0) or 0) + (getattr(u, 'cache_read_input_tokens', 0) or 0),
                  'output_tokens': u.output_tokens, 'served_by': msg.model}


def _send_openai(pv, key, base, timeout):
    if not key:
        raise ValueError('No OpenAI API key')
    content = [{'type': 'text', 'text': pv['user']}] + [{'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + i['b64']}} for i in pv['_images']]
    r = _post((base or PROVIDERS['openai']['host']) + '/v1/chat/completions', {'Authorization': 'Bearer ' + key},
              {'model': pv['model'], 'max_completion_tokens': pv['max_output_tokens'],
               'messages': [{'role': 'system', 'content': pv['system']}, {'role': 'user', 'content': content}]}, timeout)
    ch = r['choices'][0]
    text = ch['message'].get('content') or ''
    if ch.get('finish_reason') == 'length':
        text += '\n\n[Answer cut off at the output limit.]'
    u = r.get('usage') or {}
    return text, {'input_tokens': u.get('prompt_tokens', 0), 'output_tokens': u.get('completion_tokens', 0), 'served_by': r.get('model', pv['model'])}


def _send_gemini(pv, key, base, timeout):
    if not key:
        raise ValueError('No Gemini API key')
    parts = [{'text': pv['user']}] + [{'inline_data': {'mime_type': 'image/jpeg', 'data': i['b64']}} for i in pv['_images']]
    model = urllib.parse.quote(pv['model'], safe='')
    r = _post((base or PROVIDERS['gemini']['host']) + f'/v1beta/models/{model}:generateContent', {'x-goog-api-key': key},
              {'systemInstruction': {'parts': [{'text': pv['system']}]}, 'contents': [{'role': 'user', 'parts': parts}],
               'generationConfig': {'maxOutputTokens': pv['max_output_tokens']}}, timeout)
    cands = r.get('candidates') or []
    text = ''.join(p.get('text', '') for p in ((cands[0].get('content') or {}).get('parts') or [])) if cands else ''
    if not cands or cands[0].get('finishReason') in ('SAFETY', 'PROHIBITED_CONTENT', 'BLOCKLIST'):
        text += '\n\n[The model declined or returned no answer.]'
    u = r.get('usageMetadata') or {}
    return text, {'input_tokens': u.get('promptTokenCount', 0), 'output_tokens': u.get('candidatesTokenCount', 0) + u.get('thoughtsTokenCount', 0),
                  'served_by': pv['model']}


SENDERS = {'anthropic': _send_anthropic, 'openai': _send_openai, 'gemini': _send_gemini}


def send(pv, consent_digest, session_keys=None, settings=None, timeout=300, _test_base=None):
    """Send a previewed request. Requires the preview's digest as explicit consent and room under the monthly cap."""
    if consent_digest != pv.get('digest'):
        raise PermissionError('The request changed after it was previewed; preview again and confirm')
    s = settings or load_settings()
    cap, spent = float(s['monthly_cap_usd']), spent_this_month(s)
    if cap <= 0:
        raise PermissionError('Cloud AI is disabled: set a monthly spending cap in Cloud AI settings first')
    if spent + pv['max_cost_usd'] > cap:
        raise PermissionError(f"Worst-case cost ${pv['max_cost_usd']:.4f} would exceed the monthly cap (${spent:.4f} of ${cap:.2f} spent)")
    if pv['provider'] == 'anthropic' and not _have_sdk():
        raise RuntimeError('Install the Anthropic SDK: python -m pip install -r requirements-cloud.txt')
    key, where = get_key(pv['provider'], session_keys)
    base = _check_test_base(_test_base) if _test_base else None
    entry = {'time': datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat(), 'month': month_key(),
             'provider': pv['provider'], 'model': pv['model'], 'digest': pv['digest'], 'max_cost_usd': pv['max_cost_usd'],
             'images': len(pv['images']), 'status': 'sending'}
    s['ledger'].append(entry); save_settings(s)  # reserve the worst case before the request leaves
    try:
        text, usage = SENDERS[pv['provider']](pv, key, base, timeout)
    except Exception as e:
        entry['status'] = 'failed: ' + type(e).__name__
        save_settings(s)  # keep the reservation: a failed request may still have been billed
        raise
    cfg = s['providers'][pv['provider']]
    cost = (usage['input_tokens'] * float(cfg['price_in']) + usage['output_tokens'] * float(cfg['price_out'])) / 1e6
    if usage.get('served_by') not in (None, pv['model']):
        cost = max(cost, pv['max_cost_usd'])  # served by a fallback model with unknown prices: count the worst case
    entry.update(status='ok', cost_usd=round(max(cost, 0.0), 6), input_tokens=usage['input_tokens'], output_tokens=usage['output_tokens'],
                 served_by=usage.get('served_by'))
    save_settings(s)
    return {'text': text, 'usage': usage, 'cost_usd': entry['cost_usd'], 'credential': where,
            'label': f"cloud: {PROVIDERS[pv['provider']]['label']}", 'model': usage.get('served_by') or pv['model']}
