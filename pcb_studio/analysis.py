"""Functional circuit analysis from the VERIFIED graph only.

Everything here is derived from electrical (verified) nets plus pin names and
part identities, and every derived statement says what it rests on:
- rails: nets classified ground / supply / signal from pin names (candidate
  names make the classification a candidate too) and powered voltage readings
  taken against a ground net;
- power tree: converters whose input and output pins are named and verified;
- block hypotheses (decoupling, pull-up/down, divider, feedback divider), each
  with its evidence, its assumptions and the checks that would confirm it.
Nothing is concluded from visual, inferred or unknown records, and common
circuit patterns are reported as hypotheses, never as facts (protocol step 6).
"""
import re
from . import core

INPUT_WORDS = ('VIN', 'VBAT', 'VBUS', 'PVIN', 'AVIN', 'VCCIN', 'VS', 'VDDIN')
OUTPUT_WORDS = ('VOUT', 'SW', 'LX', 'VO', 'OUT', 'VREG')
FEEDBACK_WORDS = ('FB', 'ADJ', 'VFB', 'SENSE')
_NOMINAL = re.compile(r'^\+?(\d+)V(\d*)$|^\+?(\d+(?:\.\d+)?)V$')
_VALUE = re.compile(r'^(\d+(?:\.\d+)?)\s*([RKM])(\d*)$', re.I)


def nominal_voltage(name):
    """'3V3' -> 3.3, '5V' -> 5.0, '+12V' -> 12.0; None when the name carries no voltage."""
    n = name.upper().rstrip('?').replace('_', '')
    m = _NOMINAL.match(n)
    if not m:
        return None
    if m.group(1) is not None:
        return float(f"{m.group(1)}.{m.group(2) or 0}")
    return float(m.group(3))


def resistor_value(mark):
    """Ohms from an explicit marking such as '10K', '4K7', '470R', '1M'. EIA codes ('103') are not decoded: ambiguous."""
    m = _VALUE.match(str(mark or '').strip())
    if not m:
        return None
    whole, letter, frac = m.groups()
    v = float(whole) if '.' in whole else float(f'{whole}.{frac or 0}')
    return v * {'R': 1, 'K': 1e3, 'M': 1e6}[letter.upper()]


def _kind(c, ref, word, prefix):
    return word in c['kind'].lower() or re.match(prefix + r'\d', ref) is not None


def _labels(p, members):
    out = []
    for a in members:
        ref, pin = a.split(':', 1)
        lab = core.pin_label(p['parts'][ref], pin)
        if lab:
            out.append((a, lab))
    return out


def rails(p, nets):
    res = {}
    for n, members in nets.items():
        labs = _labels(p, members)
        kinds = {core._rail(l) for _, l in labs} - {None}
        kind = 'conflict' if kinds == {'ground', 'supply'} else (kinds.pop() if kinds else 'signal')
        names = sorted({l.rstrip('?') for _, l in labs if core._rail(l)})
        res[n] = {'net': n, 'kind': kind, 'names': names, 'pins': labs,
                  'confirmed': bool(labs) and not any(l.endswith('?') for _, l in labs if core._rail(l)),
                  'nominal_v': next((v for v in (nominal_voltage(x) for x in names) if v is not None), None), 'measured_v': []}
    ground_eps = {a for r in res.values() if r['kind'] == 'ground' for a in nets[r['net']]}
    net_of = {a: n for n, v in nets.items() for a in v}
    for m in p['measurements']:
        if m['mode'] != 'voltage' or m['power_state'] != 'powered':
            continue
        for x, y in ((m['a'], m['b']), (m['b'], m['a'])):
            if y in ground_eps and x in net_of:
                res[net_of[x]]['measured_v'].append({'value': m['value'], 'unit': m['unit'], 'measurement': m['id'], 'conditions': m['conditions']})
    return res


def power_tree(p, nets, rail_info):
    net_of = {a: n for n, v in nets.items() for a in v}
    stages = []
    for ref, c in p['parts'].items():
        named = {pin: core.pin_label(c, pin) for pin in c['pins']}
        ins = [pin for pin, l in named.items() if l and l.upper().rstrip('?') in INPUT_WORDS]
        outs = [pin for pin, l in named.items() if l and l.upper().rstrip('?') in OUTPUT_WORDS]
        if not ins or not outs:
            continue
        ident = c.get('identification') or {}
        st = {'part': ref, 'mpn': ident.get('mpn'), 'identity': ident.get('status', 'unidentified'),
              'inputs': [{'pin': x, 'name': named[x], 'net': net_of.get(f'{ref}:{x}')} for x in ins],
              'outputs': [{'pin': x, 'name': named[x], 'net': net_of.get(f'{ref}:{x}')} for x in outs],
              'feedback': [{'pin': x, 'name': named[x], 'net': net_of.get(f'{ref}:{x}')} for x, l in named.items() if l and l.upper().rstrip('?') in FEEDBACK_WORDS]}
        missing = [f"{ref}:{d['pin']}" for d in st['inputs'] + st['outputs'] if not d['net']]
        st['status'] = 'incomplete: unresolved ' + ', '.join(missing) if missing else ('candidate (pin names from an unconfirmed identity)' if any(
            d['name'].endswith('?') for d in st['inputs'] + st['outputs']) else 'supported by verified nets and confirmed pin names')
        stages.append(st)
    return stages


def blocks(p, nets, rail_info):
    net_of = {a: n for n, v in nets.items() for a in v}
    kind_of = lambda n: rail_info[n]['kind'] if n in rail_info else 'unresolved'
    out = []
    two_pin = {ref: c for ref, c in p['parts'].items() if len(c['pins']) == 2}
    res_ends = {}
    for ref, c in two_pin.items():
        a, b = (net_of.get(f'{ref}:{pin}') for pin in c['pins'])
        if not a or not b:
            continue
        ka, kb = kind_of(a), kind_of(b)
        cand = '' if rail_info[a]['confirmed'] and rail_info[b]['confirmed'] else ' (rail names are candidates)'
        if _kind(c, ref, 'cap', 'C') and {ka, kb} == {'supply', 'ground'}:
            sup = a if ka == 'supply' else b
            out.append({'type': 'decoupling / bulk capacitor', 'parts': [ref], 'nets': [a, b],
                        'evidence': f'{ref} joins supply net {sup} ({", ".join(rail_info[sup]["names"])}) and ground by verified links{cand}',
                        'assumptions': ['the part is a capacitor (type as annotated)', 'rail classification from pin names is correct'],
                        'checks': [f'Unpowered, discharged: measure {ref} out of circuit or compare marking/size with the BOM if available']})
        if _kind(c, ref, 'res', 'R'):
            res_ends[ref] = (a, b)
            for sig, rail in ((a, b), (b, a)):
                if kind_of(sig) == 'signal' and kind_of(rail) in ('supply', 'ground'):
                    out.append({'type': 'pull-up resistor' if kind_of(rail) == 'supply' else 'pull-down resistor', 'parts': [ref], 'nets': [sig, rail],
                                'evidence': f'{ref} between signal net {sig} and {kind_of(rail)} net {rail}{cand}',
                                'assumptions': ['the part is a resistor', 'the signal net carries a logic or bias signal (not shown by connectivity alone)'],
                                'checks': [f'Identify the pins on {sig}; confirm their function in the exact datasheet']})
    refs = sorted(res_ends)
    for i, r1 in enumerate(refs):
        for r2 in refs[i + 1:]:
            shared = set(res_ends[r1]) & set(res_ends[r2])
            for mid in shared:
                if kind_of(mid) != 'signal':
                    continue
                o1 = next(x for x in res_ends[r1] if x != mid) if len(set(res_ends[r1])) == 2 else None
                o2 = next(x for x in res_ends[r2] if x != mid) if len(set(res_ends[r2])) == 2 else None
                if not o1 or not o2:
                    continue
                ks = {kind_of(o1), kind_of(o2)}
                if 'ground' not in ks or ks == {'ground'}:
                    continue
                top, bot = (r1, r2) if kind_of(o2) == 'ground' else (r2, r1)
                fb = [a for a in nets[mid] if (core.pin_label(p['parts'][a.split(':')[0]], a.split(':')[1]) or '').upper().rstrip('?') in FEEDBACK_WORDS]
                vt, vb = resistor_value(p['parts'][top]['mark']), resistor_value(p['parts'][bot]['mark'])
                ratio = (vb / (vt + vb)) if vt and vb else None
                h = {'type': 'feedback divider' if fb else 'resistive divider', 'parts': [top, bot], 'nets': [mid],
                     'evidence': f'{top} and {bot} meet at {mid}; {bot} goes to ground' + (f'; {mid} reaches {", ".join(fb)}' if fb else ''),
                     'assumptions': ['both parts are resistors', 'values read from markings are correct' if ratio else 'values unknown (no explicit marking)'],
                     'checks': [f'Unpowered: measure {top} and {bot} with one end lifted (in-circuit readings include parallel paths)']}
                if ratio:
                    h['ratio'] = round(ratio, 5)
                    h['evidence'] += f'; marking ratio Rbot/(Rtop+Rbot) = {ratio:.4f}'
                    if fb:
                        h['assumptions'].append('regulator reference voltage must come from the EXACT datasheet: Vout = Vref / ratio')
                out.append(h)
    in_divider = {r for h in out if 'divider' in h['type'] for r in h['parts']}
    out = [h for h in out if not (h['type'].startswith('pull-') and h['parts'][0] in in_divider)]
    for h in out:
        h['status'] = 'hypothesis'
    return out


def coverage(p, nets):
    ends = core.endpoints(p)
    verified = {a for v in nets.values() for a in v}
    by_state = {s: sum(1 for e in p['connections'] if e['state'] == s and (s != 'electrical' or core.is_verified(e))) for s in core.STATES}
    ids = [(c.get('identification') or {}).get('status', 'unidentified') for c in p['parts'].values()]
    return {'endpoints': len(ends), 'resolved': len(verified), 'resolved_pct': round(100 * len(verified) / len(ends), 1) if ends else 0.0,
            'records_by_state': by_state, 'quarantined': sum(1 for e in p['connections'] if e['state'] == 'electrical' and not core.is_verified(e)), 'parts': len(p['parts']),
            'identities': {k: ids.count(k) for k in ('confirmed', 'candidate', 'unidentified')},
            'pending_ai_proposals': sum(1 for x in p.get('proposals', []) if x['status'] == 'pending')}


def analyse(p):
    """Full analysis. A contradiction stops it: nothing is derived from a conflicted graph."""
    try:
        nets = core.graph(p)
    except ValueError as e:
        return {'ok': False, 'error': str(e), 'coverage': None}
    r = rails(p, nets)
    return {'ok': True, 'coverage': coverage(p, nets), 'rails': r, 'power_tree': power_tree(p, nets, r),
            'blocks': blocks(p, nets, r), 'erc': core.erc(p), 'nets': nets,
            'basis': 'Derived only from verified (electrical) connections, pin names and part identities. '
                     'Block descriptions are hypotheses to be checked against the board and the exact datasheets.'}


def summary_text(a):
    if not a['ok']:
        return 'Analysis stopped: ' + a['error'] + '\nResolve the contradiction first; nothing is derived from a conflicted graph.'
    c = a['coverage']
    L = [f"Coverage: {c['resolved']}/{c['endpoints']} pins on verified nets ({c['resolved_pct']}%). "
         f"Records: " + ', '.join(f"{k} {v}" for k, v in c['records_by_state'].items()) +
         f". Identities: {c['identities']['confirmed']} confirmed, {c['identities']['candidate']} candidate, {c['identities']['unidentified']} unidentified."]
    if c['pending_ai_proposals']:
        L.append(f"{c['pending_ai_proposals']} AI proposals still awaiting review (not used here).")
    L.append('\nRails (from pin names):')
    rows = [r for r in a['rails'].values() if r['kind'] != 'signal']
    for r in rows:
        mv = '; measured ' + ', '.join(f"{m['value']} {m['unit']}" for m in r['measured_v']) if r['measured_v'] else ''
        L.append(f"  {r['net']}: {r['kind']} {'/'.join(r['names'])}{'' if r['confirmed'] else ' (candidate names)'}"
                 + (f"; nominal {r['nominal_v']} V from name" if r['nominal_v'] is not None else '') + mv)
    if not rows:
        L.append('  none identified (name pins from cited pinouts first)')
    L.append('\nPower stages:')
    for s in a['power_tree']:
        L.append(f"  {s['part']} {s['mpn'] or ''}: " + ', '.join(f"{d['name']}={d['net'] or 'UNRESOLVED'}" for d in s['inputs'])
                 + ' → ' + ', '.join(f"{d['name']}={d['net'] or 'UNRESOLVED'}" for d in s['outputs']) + f" [{s['status']}]")
    if not a['power_tree']:
        L.append('  none (needs parts with named input and output pins)')
    L.append('\nBlock hypotheses (verify before relying on them):')
    for h in a['blocks']:
        L.append(f"  {h['type']}: {', '.join(h['parts'])} — {h['evidence']}\n    assumes: {'; '.join(h['assumptions'])}\n    check: {'; '.join(h['checks'])}")
    if not a['blocks']:
        L.append('  none')
    L.append(f"\nERC: {len(a['erc'])} findings.")
    return '\n'.join(L)
