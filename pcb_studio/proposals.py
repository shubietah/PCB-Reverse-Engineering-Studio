"""Turn an AI answer (local model, cloud model or external agent) into reviewable proposals.

The answer is untrusted text. Only the JSON response contract from
docs/AI_ENGINEERING_PROTOCOL.md is read; anything else stays as free text in
the AI review history. Every extracted item is checked against the project:
unknown endpoints or components are dropped with a reason, and a connection the
model calls "electrical"/"verified" is downgraded to an inferred candidate,
because no AI output can verify continuity.
"""
import hashlib, json, re
from . import core

MAX_TEXT = 2_000_000
MAX_ITEMS = 500
_FENCE = re.compile(r'```(?:json)?\s*(\{.*?\})\s*```', re.S)
_STATE_MAP = {'visual': 'visual', 'visible': 'visual', 'inferred': 'inferred', 'candidate': 'inferred', 'hypothesis': 'inferred',
              'unknown': 'unknown', 'unverified': 'inferred', 'electrical': 'inferred', 'verified': 'inferred', 'confirmed': 'inferred'}


def extract_json(text):
    """Return the first JSON object in the answer (fenced block preferred), or None."""
    if len(text) > MAX_TEXT:
        raise ValueError('AI answer too large')
    cands = [m.group(1) for m in _FENCE.finditer(text)]
    start = text.find('{')
    if start >= 0:
        cands.append(text[start:text.rfind('}') + 1])
    for c in cands:
        try:
            obj = json.loads(c)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


def _s(v, n=2000):
    return '' if v is None else str(v).strip()[:n]


def parse(text, project):
    """Return {'summary', 'items': [(kind, data)], 'dropped': [reason], 'warnings': [..], 'unknowns': [..]}."""
    obj = extract_json(text)
    out = {'summary': '', 'items': [], 'dropped': [], 'warnings': [], 'unknowns': []}
    if obj is None:
        out['dropped'].append('No JSON object in the answer; kept as free text only')
        return out
    ends = set(core.endpoints(project))
    existing = {frozenset((e['a'], e['b'])) for e in project['connections']}
    out['summary'] = _s(obj.get('summary'))
    out['warnings'] = [_s(w, 500) for w in (obj.get('warnings') or [])[:50]]
    out['unknowns'] = [_s(w, 500) for w in (obj.get('unknowns') or [])[:50]]
    seen = set()
    for c in (obj.get('candidate_connections') or [])[:MAX_ITEMS]:
        if not isinstance(c, dict):
            continue
        a, b = _s(c.get('a'), 80).upper(), _s(c.get('b'), 80).upper()
        raw = _s(c.get('status') or c.get('state'), 40).lower()
        if a not in ends or b not in ends or a == b:
            out['dropped'].append(f'connection {a}-{b}: endpoint not in this project'); continue
        pair = frozenset((a, b))
        if pair in existing or pair in seen:
            out['dropped'].append(f'connection {a}-{b}: already recorded'); continue
        state = _STATE_MAP.get(raw, 'inferred')
        if raw in ('electrical', 'verified', 'confirmed'):
            out['warnings'].append(f'{a}-{b}: model claimed "{raw}"; recorded as an inferred candidate (AI cannot verify continuity)')
        seen.add(pair)
        out['items'].append(('connection', {'a': a, 'b': b, 'state': state, 'claimed': raw, 'evidence': _s(c.get('evidence')),
                                            'verification_needed': _s(c.get('verification_needed'))}))
    for c in (obj.get('components') or [])[:MAX_ITEMS]:
        if not isinstance(c, dict):
            continue
        ref, mpn = _s(c.get('reference'), 40).upper(), _s(c.get('candidate_mpn'), 120)
        if not mpn or mpn.lower() in ('null', 'none', 'unknown'):
            continue  # an inventory line without an identity is not a proposal
        if ref not in project['parts']:
            out['dropped'].append(f'identification {ref}: component not in this project'); continue
        out['items'].append(('identification', {'ref': ref, 'mpn': mpn, 'package': _s(c.get('package'), 60),
                                                'marking': _s(c.get('candidate_marking'), 120),
                                                'evidence': _s(c.get('evidence')), 'uncertainty': _s(c.get('uncertainty'))}))
    for c in (obj.get('next_checks') or [])[:MAX_ITEMS]:
        if not isinstance(c, dict):
            continue
        eps = [_s(x, 80).upper() for x in (c.get('endpoints') or [])][:8]
        out['items'].append(('check', {'endpoints': eps, 'known_endpoints': all(x in ends for x in eps) and bool(eps),
                                       'method': _s(c.get('method'), 500), 'conditions': _s(c.get('conditions'), 500), 'reason': _s(c.get('reason'), 1000)}))
    return out


def record(project, text, label, model='', kind='local'):
    """Store the raw answer in ai_reviews and its parsed items as pending proposals. Returns the parse result."""
    sha = hashlib.sha256(text.encode('utf-8')).hexdigest()
    res = parse(text, project)
    project['ai_reviews'].append({'source': label, 'model': model, 'kind': kind, 'time': core.now(), 'sha256': sha, 'text': text,
                                  'parse': {'items': len(res['items']), 'dropped': res['dropped'], 'warnings': res['warnings']}})
    origin = {'label': label, 'model': model, 'kind': kind, 'response_sha256': sha}
    res['ids'] = [core.add_proposal(project, k, d, origin) for k, d in res['items']]
    core.log(project, 'ai_answer', f'{label} {model}: {len(res["ids"])} proposals, {len(res["dropped"])} dropped, sha256={sha[:12]}')
    return res


def describe(pr):
    d = pr['data']
    if pr['kind'] == 'connection':
        return f"{d['a']} – {d['b']} as {core.STATE_LABELS[d['state']]}" + (f" (model said {d['claimed']})" if d.get('claimed') not in ('', d['state']) else '')
    if pr['kind'] == 'identification':
        return f"{d['ref']} = {d['mpn']}" + (f" ({d['package']})" if d.get('package') else '')
    return f"Check {' – '.join(d['endpoints']) or '(no endpoints)'}: {d['method']}"
