"""Optional cloud AI adapters (Anthropic Claude, OpenAI, Google Gemini). Off by default.

Rules enforced here, not just in the GUI:
- Nothing is sent without a preview. build_preview() returns the exact text,
  the list of images (name, size, SHA-256) and a worst-case cost. send()
  RECOMPUTES the digest from the request it is about to transmit (destination,
  model, options, system and user text, and the SHA-256 of the actual image
  bytes) and refuses unless it equals the digest the person approved; the
  request is then frozen (deep copy) for transmission. Any change after the
  preview needs a new consent (v0.12, finding F04).
- A monthly spending cap must be set (default 0 = cloud disabled). The worst
  case (estimated input + the full output allowance at the configured prices)
  is recomputed in send() from current settings and must fit in what is left
  of the cap. The cap is a LOCAL ESTIMATE, not a limit the provider enforces:
  also set a spending limit in the provider's console.
- The ledger is updated under a cross-process file lock: the worst case is
  reserved before the request leaves and reconciled with the reported usage
  afterwards (missing usage keeps the reservation; failures keep it too, since
  a failed request may still be billed). Non-finite or negative prices, caps
  or ledger amounts are refused (v0.12, finding F06).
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
import base64, copy, datetime, hashlib, io, json, math, os, urllib.parse, urllib.request, uuid
from pathlib import Path
from PIL import Image
from . import ai, locking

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


def money(x, what='amount'):
    """A finite, non-negative number (USD or USD per million tokens). NaN, infinity and negatives are refused."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise ValueError(f'{what} must be a number') from None
    if not math.isfinite(v) or v < 0:
        raise ValueError(f'{what} must be a finite, non-negative number')
    return v


def load_settings():
    s = default_settings()
    p = config_path()
    if p.is_file() and p.stat().st_size < 5_000_000:
        data = json.loads(p.read_text(encoding='utf-8'))
        try:
            s['monthly_cap_usd'] = money(data.get('monthly_cap_usd', 0), 'Monthly cap')
        except ValueError:
            s['monthly_cap_usd'] = 0.0  # unreadable cap: cloud stays disabled until it is set again
        s['fallbacks'] = bool(data.get('fallbacks', True))
        for k, v in (data.get('providers') or {}).items():
            if k in s['providers']:
                s['providers'][k].update({x: v[x] for x in ('model', 'price_in', 'price_out', 'max_output_tokens') if x in v})
                for x in ('price_in', 'price_out'):
                    if s['providers'][k][x] is not None:
                        try:
                            s['providers'][k][x] = money(s['providers'][k][x])
                        except ValueError:
                            s['providers'][k][x] = None  # must be entered again before any request
        s['ledger'] = list(data.get('ledger') or [])[-5000:]
    return s


def _write_settings(s):
    p = config_path(); p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(s, indent=2)
    if any(m in text for m in ('sk-ant-', 'sk-proj-', 'AIza')):
        raise ValueError('Refusing to write something that looks like an API key into the settings file')
    from .core import _atomic_write
    _atomic_write(p, text)


def save_settings(s):
    """Save settings. The ledger on disk is kept as it is (only send() changes it, under the lock), so a settings
    dialog holding an old copy cannot erase reservations made by another window meanwhile."""
    money(s.get('monthly_cap_usd', 0), 'Monthly cap')
    for k, v in s.get('providers', {}).items():
        for x in ('price_in', 'price_out'):
            if v.get(x) is not None:
                money(v[x], f'{k} {x}')
    with locking.file_lock(config_path()):
        disk = load_settings()['ledger'] if config_path().is_file() else list(s.get('ledger') or [])
        _write_settings(dict(s, ledger=disk))


def month_key(t=None):
    return (t or datetime.datetime.now(datetime.timezone.utc)).strftime('%Y-%m')


def _entry_amount(e):
    if e.get('cost_usd') is not None:
        return money(e['cost_usd'], 'ledger cost')
    return money(e.get('reserved_usd', e.get('max_cost_usd', 0)) or 0, 'ledger reservation')


def spent_this_month(s):
    """Spent + reserved this month (local estimate). Raises ValueError on a corrupted ledger: sending then stops."""
    m = month_key()
    try:
        return round(sum(_entry_amount(e) for e in s['ledger'] if e.get('month') == m), 6)
    except ValueError as e:
        raise ValueError(f'The cloud spending ledger ({config_path()}) is corrupted ({e}); fix or remove the bad entry before sending') from None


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
    if cfg.get('price_in') is None or cfg.get('price_out') is None:
        raise ValueError('Enter the model prices (USD per million input and output tokens) so the cost cap can be enforced')
    money(cfg['price_in'], 'Input price'); money(cfg['price_out'], 'Output price')
    if not str(question).strip():
        raise ValueError('Enter a question')
    user = str(question).strip() + '\n\nProject context (untrusted observations, minimised):\n' + json.dumps(minimise(project), ensure_ascii=False, sort_keys=True)
    if references.strip():
        user += ai.REFERENCE_HEADER + references
    user += ('\n\nAnswer with the JSON response contract from the protocol. AI proposals are candidates only; '
             'never mark a connection electrical/verified.')
    imgs = [_image(x) for x in images]
    max_out = int(cfg.get('max_output_tokens') or 16000)
    if not 1 <= max_out <= 1_000_000:
        raise ValueError('Maximum output tokens must be between 1 and 1,000,000')
    fb = provider == 'anthropic' and s.get('fallbacks', True) and model in CLAUDE_FALLBACK
    body = {'provider': provider, 'host': PROVIDERS[provider]['host'], 'model': model, 'system': ai.RULES, 'user': user,
            'images': [{k: i[k] for k in ('name', 'width', 'height', 'bytes', 'sha256')} for i in imgs], 'max_output_tokens': max_out, 'fallbacks': fb}
    est_in, max_cost = worst_case(body, s)
    pv = {**body, 'estimated_input_tokens': est_in, 'max_cost_usd': round(max_cost, 4),
          'cap_usd': s['monthly_cap_usd'], 'spent_usd': spent_this_month(s), '_images': imgs}
    pv['digest'] = request_digest(pv)
    return pv


REQUEST_FIELDS = ('provider', 'host', 'model', 'system', 'user', 'max_output_tokens', 'fallbacks')


def _actual_images(pv):
    """Image metadata recomputed from the bytes that would actually be sent."""
    out = []
    for i in pv.get('_images') or []:
        data = base64.b64decode(i['b64'], validate=True)
        out.append({'name': i['name'], 'width': i['width'], 'height': i['height'], 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
    return out


def request_digest(pv):
    """SHA-256 over everything that leaves the computer: destination, model, options, text and actual image bytes."""
    body = {k: pv[k] for k in REQUEST_FIELDS}
    body['images'] = _actual_images(pv)
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()


def worst_case(body, s):
    """(estimated input tokens, worst-case cost USD) at the CURRENT settings' prices. A local estimate, not a provider limit."""
    cfg = s['providers'][body['provider']]
    if cfg.get('price_in') is None or cfg.get('price_out') is None:
        raise ValueError('Enter the model prices (USD per million input and output tokens) so the cost cap can be enforced')
    price_in, price_out = money(cfg['price_in'], 'Input price'), money(cfg['price_out'], 'Output price')
    n_images = len(body.get('images') or body.get('_images') or [])
    est_in = math.ceil(len((body['system'] + body['user']).encode('utf-8')) / CHARS_PER_TOKEN) + IMAGE_TOKENS * n_images
    max_cost = (est_in * price_in + int(body['max_output_tokens']) * price_out) / 1e6 * (FALLBACK_COST_FACTOR if body['fallbacks'] else 1)
    return est_in, money(max_cost, 'Worst-case cost')


def preview_text(pv):
    lines = [f"Destination: {PROVIDERS[pv['provider']]['label']} ({pv['host']}), model {pv['model']}" + (' with refusal fallback' if pv['fallbacks'] else ''),
             f"Worst-case cost: ${pv['max_cost_usd']:.4f} (≈{pv['estimated_input_tokens']} input tokens + up to {pv['max_output_tokens']} output tokens). "
             f"Spent or reserved this month ${pv['spent_usd']:.4f} of ${pv['cap_usd']:.2f} cap.",
             'The cap is a local estimate kept on this computer, not a limit the provider enforces: also set a spending limit in the provider console.',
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
    """Send a previewed request. Requires the preview's digest as explicit consent and room under the monthly cap.

    The digest is recomputed from the request that is about to be transmitted, so editing the text, model, options,
    destination or image bytes after the preview is refused. The ledger is read and written under a file lock."""
    if pv.get('provider') not in PROVIDERS or pv.get('host') != PROVIDERS[pv['provider']]['host']:
        raise PermissionError('Unknown provider or destination changed after the preview; preview again and confirm')
    try:
        actual = request_digest(pv)
        shown = [{k: i[k] for k in ('name', 'width', 'height', 'bytes', 'sha256')} for i in pv.get('images') or []]
    except (KeyError, TypeError, ValueError) as e:
        raise PermissionError(f'The previewed request is malformed ({type(e).__name__}); preview again') from None
    if consent_digest != actual or pv.get('digest') != actual or shown != _actual_images(pv):
        raise PermissionError('The request changed after it was previewed; preview again and confirm')
    frozen = copy.deepcopy({k: pv[k] for k in REQUEST_FIELDS + ('images', '_images')})  # what is checked is what is sent
    s = settings or load_settings()
    cap = money(s['monthly_cap_usd'], 'Monthly cap')
    _, max_cost = worst_case(frozen, s)  # recomputed: an edited max_cost_usd in the preview has no effect
    max_cost = round(max_cost, 6)
    if cap <= 0:
        raise PermissionError('Cloud AI is disabled: set a monthly spending cap in Cloud AI settings first')
    if frozen['provider'] == 'anthropic' and not _have_sdk():
        raise RuntimeError('Install the Anthropic SDK: python -m pip install -r requirements-cloud.txt')
    key, where = get_key(frozen['provider'], session_keys)
    base = _check_test_base(_test_base) if _test_base else None
    entry = {'id': uuid.uuid4().hex, 'time': datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat(), 'month': month_key(),
             'provider': frozen['provider'], 'model': frozen['model'], 'digest': actual, 'max_cost_usd': max_cost, 'reserved_usd': max_cost,
             'images': len(frozen['images']), 'status': 'reserved'}
    with locking.file_lock(config_path()):  # reserve the worst case before the request leaves; no other process can interleave
        disk = load_settings()
        spent = spent_this_month(disk)
        if spent + max_cost > cap:
            raise PermissionError(f"Worst-case cost ${max_cost:.4f} would exceed the monthly cap (${spent:.4f} of ${cap:.2f} spent or reserved)")
        disk['ledger'].append(entry); _write_settings(disk)
    try:
        text, usage = SENDERS[frozen['provider']](frozen, key, base, timeout)
    except Exception as e:
        _reconcile(entry['id'], status='failed: ' + type(e).__name__)  # keep the reservation: a failed request may still be billed
        raise
    cfg = s['providers'][frozen['provider']]
    ok_usage = all(isinstance(usage.get(k), int) and usage[k] >= 0 for k in ('input_tokens', 'output_tokens'))
    if not ok_usage:
        cost, status = max_cost, 'ok: usage not reported, worst case kept'
    else:
        cost = (usage['input_tokens'] * money(cfg['price_in']) + usage['output_tokens'] * money(cfg['price_out'])) / 1e6
        status = 'ok'
        if usage.get('served_by') not in (None, frozen['model']):
            cost, status = max(cost, max_cost), 'ok: served by a fallback model, worst case kept'  # unknown prices
        elif cost > max_cost:
            status = 'ok: actual cost above the estimate'
    entry = _reconcile(entry['id'], status=status, cost_usd=round(money(cost), 6),
                       input_tokens=usage.get('input_tokens'), output_tokens=usage.get('output_tokens'), served_by=usage.get('served_by'))
    return {'text': text, 'usage': usage, 'cost_usd': entry['cost_usd'], 'credential': where,
            'label': f"cloud: {PROVIDERS[frozen['provider']]['label']}", 'model': usage.get('served_by') or frozen['model']}


def _reconcile(entry_id, **fields):
    """Update a ledger reservation under the lock. Returns the updated entry."""
    with locking.file_lock(config_path()):
        disk = load_settings()
        for e in disk['ledger']:
            if e.get('id') == entry_id:
                e.update(fields); _write_settings(disk); return e
        e = {'id': entry_id, 'month': month_key(), **fields}  # reservation vanished (file edited): record anyway
        e.setdefault('cost_usd', None)
        disk['ledger'].append(e); _write_settings(disk); return e
