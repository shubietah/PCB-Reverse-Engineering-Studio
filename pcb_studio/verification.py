"""Electrical verification policy (v0.12, schema 8) — the single gate for verified connectivity.

Desktop, web UI, CLI, importers and AI proposals all reach the evidence graph
through core.set_connection_state(), which calls build_record() here. A link
becomes verified (electrical) only with a structured verification record:

* ``measurement`` evidence: one or more readings between EXACTLY the link's two
  endpoints, taken unpowered, in resistance or continuity mode, with a unit
  that can be read as ohms (or a continuity tone). The reviewer must state
  that the copper path was inspected and does not pass through a component
  (zero-ohm link, fuse, inductor, ferrite, resistor): a low reading through a
  component is not conductive equivalence.
    - reading <= DIRECT_MAX_OHMS: accepted;
    - DIRECT_MAX_OHMS < reading <= EXCEPTION_MAX_OHMS, or a continuity tone
      without an ohm value: accepted only with a written, reviewed exception
      (e.g. "long 0.2 mm trace, 4-wire measurement not available");
    - above EXCEPTION_MAX_OHMS, diode, voltage or any other mode: refused;
    - any unpowered resistance/continuity reading between the same endpoints
      that indicates an open circuit makes the evidence ambiguous: refused
      until that reading is retracted with a reason or re-measured.
* ``documentation`` evidence: an independent, authoritative connectivity
  source (authorized CAD netlist, manufacturer schematic) identified by a
  reference precise enough to find again (document, revision, page or hash).

Both need a named reviewer and a written justification. The record is stored
on the connection and in its history; validate() re-checks it on every load
and save, and quarantines links whose record is missing or no longer holds.

The thresholds are local engineering defaults, not universal truths: lead
resistance, meter range and trace geometry matter, which is why the band in
between needs a written exception instead of a silent pass.
"""
import math

POLICY = 'pcb-studio-verification/1'
DIRECT_MAX_OHMS = 1.0
EXCEPTION_MAX_OHMS = 10.0
OPEN_MIN_OHMS = EXCEPTION_MAX_OHMS  # an unpowered reading above this between two pins says "not the same copper"
EVIDENCE_TYPES = ('measurement', 'documentation')
TONE_UNITS = ('beep', 'tone', 'short', 'pass', 'closed')
OPEN_UNITS = ('open', 'ol', 'o.l', 'o.l.', 'overload', 'inf', '∞')
_OHM_WORDS = ('ω', 'ohm', 'ohms', 'r', 'Ω'.lower())
_PREFIX = {'µ': 1e-6, 'u': 1e-6, 'm': 1e-3, 'k': 1e3, 'K': 1e3, 'M': 1e6, 'G': 1e9}
UNIT_FAMILIES = {  # accepted unit spellings per mode, checked when a reading is recorded (not on legacy load)
    'voltage': ('v', 'vdc', 'vac', 'v dc', 'v ac', 'mv', 'mvdc', 'mvac', 'kv', 'µv', 'uv'),
    'diode': ('v', 'vdc', 'mv'),
    'current': ('a', 'adc', 'aac', 'ma', 'madc', 'maac', 'µa', 'ua', 'na', 'ka'),
    'frequency': ('hz', 'khz', 'mhz', 'ghz'),
    'capacitance': ('f', 'mf', 'µf', 'uf', 'nf', 'pf'),
}


def to_ohms(value, unit):
    """Return the reading in ohms, or None if the unit is not a resistance unit."""
    u = str(unit).strip().replace('Ω', 'ohm').replace('Ω', 'ohm')
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    if u.lower() in _OHM_WORDS:
        return v
    if len(u) > 1 and u[0] in _PREFIX and u[1:].lower() in _OHM_WORDS:
        return v * _PREFIX[u[0]]
    if len(u) > 1 and u[0].lower() in ('k', 'g') and u[1:].lower() in _OHM_WORDS:
        return v * _PREFIX[u[0].upper() if u[0].lower() == 'g' else 'k']
    return None


def check_unit(mode, value, unit):
    """Refuse readings whose unit does not fit the mode (e.g. a resistance in volts) or that are physically invalid."""
    u = str(unit).strip()
    if mode in ('resistance',):
        ohms = to_ohms(value, u)
        if ohms is None:
            raise ValueError(f'A resistance reading needs an ohm unit (Ω, mΩ, kΩ, MΩ, ohm); got {u!r}')
        if ohms < 0:
            raise ValueError('A negative resistance is not a valid reading; check the probes and the meter range')
    elif mode == 'continuity':
        if u.lower() in TONE_UNITS + OPEN_UNITS:
            return
        ohms = to_ohms(value, u)
        if ohms is None:
            raise ValueError(f'A continuity reading needs an ohm unit or one of {", ".join(TONE_UNITS + ("open",))}; got {u!r}')
        if ohms < 0:
            raise ValueError('A negative continuity resistance is not a valid reading')
    elif mode in UNIT_FAMILIES:
        if u.lower().replace(' ', '') not in {x.replace(' ', '') for x in UNIT_FAMILIES[mode]}:
            raise ValueError(f'Unit {u!r} does not fit a {mode} reading (expected e.g. {UNIT_FAMILIES[mode][0].upper()})')


def reading_ohms(m):
    """(ohms or None, kind) for a resistance/continuity reading: kind is 'ohms', 'tone', 'open' or 'invalid'."""
    if m.get('mode') not in ('resistance', 'continuity'):
        return None, 'invalid'
    u = str(m.get('unit', '')).strip().lower()
    if m['mode'] == 'continuity' and u in TONE_UNITS:
        return None, 'tone'
    if u in OPEN_UNITS:
        return None, 'open'
    ohms = to_ohms(m.get('value'), m.get('unit', ''))
    if ohms is None or ohms < 0:
        return None, 'invalid'
    return ohms, 'ohms'


def indicates_open(m):
    """True if an unpowered, non-retracted resistance/continuity reading says the endpoints are NOT the same copper."""
    if m.get('retracted') or m.get('power_state') != 'unpowered':
        return False
    ohms, kind = reading_ohms(m)
    return kind == 'open' or (kind == 'ohms' and ohms > OPEN_MIN_OHMS)


def _snapshot(m):
    ohms, kind = reading_ohms(m)
    return {'id': m['id'], 'mode': m['mode'], 'value': m['value'], 'unit': m['unit'], 'ohms': ohms, 'kind': kind,
            'power_state': m['power_state'], 'instrument': m.get('instrument', ''), 'source': m.get('source', 'manual')}


def evaluate(p, a, b, evidence_type, measurement_ids=(), reviewer='', justification='', reference='', exception='', path_inspected=False):
    """Check the evidence for verifying a link a-b. Returns the list of problems (empty = acceptable)."""
    problems = []
    if evidence_type not in EVIDENCE_TYPES:
        return [f'Choose the verification basis: {" or ".join(EVIDENCE_TYPES)}']
    if not str(reviewer).strip():
        problems.append('Name the reviewer who checked the evidence')
    if not str(justification).strip():
        problems.append('Write the justification (what was measured or which document shows it)')
    by_id = {m['id']: m for m in p.get('measurements', [])}
    ends = {a, b}
    if evidence_type == 'documentation':
        if len(str(reference).strip()) < 8:
            problems.append('Documentation evidence needs a precise reference (document, revision, page or file hash)')
        for mid in measurement_ids:  # optional supporting readings must still be consistent
            m = by_id.get(mid)
            if m is None or {m['a'], m['b']} != ends:
                problems.append(f'Linked reading {mid} is unknown or between different endpoints')
        return problems
    if not measurement_ids:
        problems.append('Link at least one unpowered resistance or continuity reading between these two endpoints')
    if not path_inspected:
        problems.append('Confirm that the copper path was inspected and does not pass through a component '
                        '(a low reading through a zero-ohm link, fuse, inductor or resistor is not the same net)')
    needs_exception = []
    seen = set()
    for mid in measurement_ids:
        if mid in seen:
            problems.append(f'Reading {mid} is linked twice'); continue
        seen.add(mid)
        m = by_id.get(mid)
        if m is None:
            problems.append(f'Linked reading {mid} does not exist'); continue
        if {m['a'], m['b']} != ends:
            problems.append(f'Linked reading {mid} is between different endpoints ({m["a"]} - {m["b"]})'); continue
        if m.get('retracted'):
            problems.append(f'Linked reading {mid} was retracted'); continue
        if m.get('power_state') != 'unpowered':
            problems.append(f'Linked reading {mid} was not taken unpowered (power state {m.get("power_state")}); only unpowered, discharged readings count')
            continue
        ohms, kind = reading_ohms(m)
        if m['mode'] not in ('resistance', 'continuity'):
            problems.append(f'Linked reading {mid} is a {m["mode"]} reading; only resistance or continuity establishes conductive equivalence')
        elif kind == 'invalid':
            problems.append(f'Linked reading {mid} has unit {m["unit"]!r}, which is not a resistance unit')
        elif kind == 'open':
            problems.append(f'Linked reading {mid} shows an open circuit')
        elif kind == 'tone':
            needs_exception.append(f'{mid}: continuity tone without an ohm value (a beep alone does not prove direct copper)')
        elif ohms > EXCEPTION_MAX_OHMS:
            problems.append(f'Linked reading {mid} is {ohms:g} Ω, above {EXCEPTION_MAX_OHMS:g} Ω: not direct copper equivalence')
        elif ohms > DIRECT_MAX_OHMS:
            needs_exception.append(f'{mid}: {ohms:g} Ω is above {DIRECT_MAX_OHMS:g} Ω')
    if needs_exception and not str(exception).strip():
        problems.append('These readings need a written, reviewed exception: ' + '; '.join(needs_exception))
    conflicting = [m['id'] for m in p.get('measurements', []) if {m['a'], m['b']} == ends and indicates_open(m)]
    if conflicting:
        problems.append('Ambiguous evidence: reading(s) ' + ', '.join(conflicting) + ' between the same endpoints show an open circuit. '
                        'Re-measure, or retract the wrong reading with a reason, before verifying')
    return problems


def build_record(p, a, b, evidence_type, measurement_ids=(), reviewer='', justification='', reference='', exception='',
                 path_inspected=False, time=None):
    problems = evaluate(p, a, b, evidence_type, measurement_ids, reviewer, justification, reference, exception, path_inspected)
    if problems:
        raise ValueError('Cannot verify this link:\n- ' + '\n- '.join(problems))
    by_id = {m['id']: m for m in p.get('measurements', [])}
    readings = [_snapshot(by_id[mid]) for mid in measurement_ids]
    return {'policy': POLICY, 'type': evidence_type, 'endpoints': sorted([a, b]), 'measurements': list(measurement_ids),
            'readings': readings, 'instrument': '; '.join(sorted({r['instrument'] for r in readings if r['instrument']})),
            'power_state': 'unpowered' if readings else None, 'reviewer': str(reviewer).strip(), 'time': time,
            'justification': str(justification).strip(), 'reference': str(reference).strip(), 'exception': str(exception).strip(),
            'path_inspected': bool(path_inspected),
            'thresholds_ohm': {'direct_max': DIRECT_MAX_OHMS, 'exception_max': EXCEPTION_MAX_OHMS}}


def recheck(p, e):
    """Re-validate a stored verification record against the current project. Returns a reason string, or None if it holds."""
    rec = e.get('verification')
    if not isinstance(rec, dict):
        return 'no structured verification record (legacy or edited file); re-verify with readings or documentation'
    if rec.get('policy') != POLICY:
        return f'unknown verification policy {rec.get("policy")!r}'
    if sorted([e['a'], e['b']]) != rec.get('endpoints'):
        return 'verification record is for different endpoints'
    mids = rec.get('measurements') or []
    if not isinstance(mids, list) or not all(isinstance(x, str) for x in mids):
        return 'verification record has malformed measurement references'
    problems = evaluate(p, e['a'], e['b'], rec.get('type'), mids, rec.get('reviewer', ''), rec.get('justification', ''),
                        rec.get('reference', ''), rec.get('exception', ''), rec.get('path_inspected', False))
    if problems:
        return '; '.join(problems)
    by_id = {m['id']: m for m in p.get('measurements', [])}
    for snap in rec.get('readings') or []:
        m = by_id.get(snap.get('id'))
        if m is None or any(m.get(k) != snap.get(k) for k in ('mode', 'value', 'unit', 'power_state')):
            return f'reading {snap.get("id")} changed after the link was verified'
    if len(rec.get('readings') or []) != len(mids):
        return 'verification record readings do not match its measurement references'
    return None
