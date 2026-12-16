"""Project data model and conservative electrical graph.

Platform-neutral and free of network dependencies so it can be reused by the
desktop GUI, tests, command-line tools and an eventual web service.

Connectivity evidence classes (never merged with each other):

* ``electrical`` - verified: direct electrical equivalence confirmed by a
  technician (measurement plus inspection / documentation). Only these
  records merge endpoints into verified nets.
* ``visual``     - a continuous copper path is visible in a photograph.
* ``inferred``   - deduced from topology, datasheets or AI proposals.
* ``unknown``    - investigated but inconclusive; kept so the question is
  not lost and is not silently treated as "no connection".
* ``rejected``   - shown NOT to be directly connected.  A rejected record
  inside a verified net is a contradiction and blocks verified export.

Endpoints that appear in no electrical record are reported as unresolved.
"""
import json, re, math, csv, html, os, uuid, hashlib, datetime, tempfile
from pathlib import Path
from collections import defaultdict
from . import geometry, verification

SCHEMA_VERSION = 8
STATES = ('inferred', 'visual', 'electrical', 'unknown', 'rejected')
STATE_LABELS = {
    'electrical': 'verified (electrical)',
    'visual': 'visual candidate',
    'inferred': 'inferred candidate',
    'unknown': 'unknown / inconclusive',
    'rejected': 'rejected (not connected)',
}
SOURCES = ('manual', 'ai', 'import', 'vision')
SIDES = ('front', 'back')
MEASUREMENT_MODES = ('continuity', 'resistance', 'diode', 'voltage', 'current', 'frequency', 'capacitance', 'other')
POWER_STATES = ('unpowered', 'powered', 'unknown')
# Modes that inject test current: only valid (and safe for the meter) on an unpowered, discharged board.
UNPOWERED_ONLY = ('continuity', 'resistance', 'diode', 'capacitance')
MAX_PROJECT_BYTES = 64 * 1024 * 1024
QUARANTINE_LABEL = 'quarantined (was verified; evidence does not meet the verification policy)'
MAX_AUDIT = 20000
EXPORT_FILES = ('verified-netlist.json', 'connectivity-report.json', 'components.csv', 'connections.csv',
                'measurements.csv', 'schematic.svg', 'verified.net', 'project-snapshot.json',
                'schematic.kicad_sch', 'boardview.brd', 'erc-report.json', 'analysis.json', 'report.html',
                'boardview-manifest.json', 'export-audit.json', 'export-manifest.json')


def is_verified(e):
    """True only for an electrical record that is not quarantined. Use this, not e['state'] == 'electrical'."""
    return e.get('state') == 'electrical' and not e.get('quarantine')


def state_label(e):
    return QUARANTINE_LABEL if e.get('state') == 'electrical' and e.get('quarantine') else STATE_LABELS[e['state']]


def now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def new_id():
    return uuid.uuid4().hex[:12]


def new_project(name='Untitled'):
    return {'version': SCHEMA_VERSION, 'name': str(name), 'images': {}, 'image_meta': {}, 'parts': {},
            'connections': [], 'measurements': [], 'notes': '', 'ai_reviews': [], 'audit': [],
            'landmarks': [], 'calibration': {}, 'registration': None,
            'view': {s: {'rotation': 0, 'mirror': False} for s in SIDES}, 'proposals': [], 'diagnosis': []}


def finite(x):
    x = float(x)
    if not math.isfinite(x):
        raise ValueError('Non-finite number')
    return x


def log(p, action, detail=''):
    """Append an audit record. The audit trail is append-only by convention."""
    p.setdefault('audit', []).append({'time': now(), 'action': str(action), 'detail': str(detail)[:2000]})
    if len(p['audit']) > MAX_AUDIT:
        del p['audit'][:len(p['audit']) - MAX_AUDIT]


# --- components -----------------------------------------------------------

def _check_part(ref, side, x, y, pins):
    ref = str(ref).strip().upper()
    pins = [str(v).strip() for v in pins]
    if not re.fullmatch(r'[A-Z][A-Z0-9_-]{0,39}', ref):
        raise ValueError('Unique reference required, e.g. U1')
    if side not in SIDES or not pins or len(pins) > 256 or len(set(pins)) != len(pins) or any(not v or ':' in v or len(v) > 16 for v in pins):
        raise ValueError('Invalid side or pins')
    x, y = finite(x), finite(y)
    if not 0 <= x <= 1 or not 0 <= y <= 1:
        raise ValueError('Coordinates outside image')
    return ref, pins, x, y


def add_part(p, ref, kind, mark, side, x, y, pins):
    ref, pins, x, y = _check_part(ref, side, x, y, pins)
    if ref in p['parts']:
        raise ValueError('Unique reference required, e.g. U1')
    p['parts'][ref] = _blank_part(kind, mark, side, x, y, pins)
    log(p, 'add_part', f'{ref} {kind} {mark!r} {side} pins={",".join(pins)}')
    return ref


def _blank_part(kind, mark, side, x, y, pins):
    return {'kind': str(kind), 'mark': str(mark), 'side': side, 'x': x, 'y': y, 'pins': {v: None for v in pins},
            'package': '', 'identification': None, 'pin_names': {}, 'bbox': None}


def set_bbox(p, ref, bbox, origin='manual'):
    """Store a component outline [x0, y0, x1, y1] (normalised). origin records who proposed it."""
    b = [finite(v) for v in bbox]
    if len(b) != 4 or not all(0 <= v <= 1 for v in b) or b[0] >= b[2] or b[1] >= b[3]:
        raise ValueError('Invalid component outline')
    p['parts'][ref]['bbox'] = b
    log(p, 'set_bbox', f'{ref} {b} ({origin})')


ID_SOURCES = ('manual', 'knowledgebase', 'ocr', 'ai')


def set_identification(p, ref, mpn, manufacturer='', package='', citations=(), source='manual', note=''):
    """Record a CANDIDATE part identity with its citations. Never confirmed automatically."""
    if ref not in p['parts']:
        raise ValueError('Unknown component')
    if not str(mpn).strip() or source not in ID_SOURCES:
        raise ValueError('MPN and a valid source are required')
    p['parts'][ref]['identification'] = {'mpn': str(mpn).strip(), 'manufacturer': str(manufacturer), 'package': str(package),
                                         'status': 'candidate', 'source': source, 'citations': list(citations), 'note': str(note),
                                         'evidence': '', 'time': now()}
    if package and not p['parts'][ref]['package']:
        p['parts'][ref]['package'] = str(package)
    log(p, 'set_identification', f'{ref} candidate {mpn} {package} ({source})')


def confirm_identification(p, ref, evidence):
    ident = p['parts'].get(ref, {}).get('identification')
    if not ident:
        raise ValueError('No candidate identification to confirm')
    if not str(evidence).strip():
        raise ValueError('Describe the evidence (e.g. full marking + package + logo matched datasheet, or measured part)')
    ident['status'] = 'confirmed'; ident['evidence'] = str(evidence); ident['time'] = now()
    log(p, 'confirm_identification', f'{ref} {ident["mpn"]}: {evidence}')


def clear_identification(p, ref):
    p['parts'][ref]['identification'] = None
    p['parts'][ref]['pin_names'] = {}
    log(p, 'clear_identification', ref)


def apply_pin_names(p, ref, pins, citation=None):
    """Attach pin names from a cited pinout table. Pin numbers must match exactly.

    Names inherit the identification status: they remain 'candidate' until the
    identification is confirmed. They never create connections."""
    c = p['parts'].get(ref)
    if not c or not c['identification']:
        raise ValueError('Set a candidate identification first')
    table = {str(x['pin']): str(x['name']) for x in pins}
    if set(table) != set(c['pins']):
        raise ValueError(f'Pin numbers differ: component has {sorted(c["pins"])}, pinout has {sorted(table)}')
    c['pin_names'] = {pin: {'name': name, 'citation': citation} for pin, name in table.items()}
    log(p, 'apply_pin_names', f'{ref} ' + ', '.join(f'{k}={v}' for k, v in table.items()))


def pin_label(c, pin):
    """Pin name for display: '?' suffix while the identity is unconfirmed."""
    n = c.get('pin_names', {}).get(pin)
    if not n:
        return ''
    confirmed = (c.get('identification') or {}).get('status') == 'confirmed'
    return n['name'] + ('' if confirmed else '?')


def delete_part(p, ref):
    if ref not in p['parts']:
        raise ValueError('Unknown component')
    del p['parts'][ref]
    touches = lambda e: any(e[k].split(':', 1)[0] == ref for k in ('a', 'b'))
    removed = [e for e in p['connections'] if touches(e)]
    p['connections'] = [e for e in p['connections'] if not touches(e)]
    gone = {m['id'] for m in p['measurements'] if touches(m)}
    p['measurements'] = [m for m in p['measurements'] if not touches(m)]
    for d in p.get('diagnosis', []):
        if gone & set(d['observations']):
            d['observations'] = [x for x in d['observations'] if x not in gone]
            d['history'].append({'time': now(), 'note': f'readings removed with component {ref}'})
    log(p, 'delete_part', f'{ref}; removed {len(removed)} connection records and {len(gone)} readings')


def _rewrite_ref(rec, old, new):
    for k in ('a', 'b'):
        r, pin = rec[k].split(':', 1)
        if r == old:
            rec[k] = f'{new}:{pin}'


def edit_part(p, ref, kind=None, mark=None, new_ref=None, pins=None, package=None):
    """Edit component attributes. Pins may be added or renamed only if the
    removed pins carry no connection or measurement records."""
    if ref not in p['parts']:
        raise ValueError('Unknown component')
    c = p['parts'][ref]
    changes = []
    if pins is not None:
        _, pins, _, _ = _check_part(ref, c['side'], c['x'], c['y'], pins)
        removed = set(c['pins']) - set(pins)
        used = {rec[k] for rec in p['connections'] + p['measurements'] for k in ('a', 'b')}
        busy = sorted(f'{ref}:{x}' for x in removed if f'{ref}:{x}' in used)
        if busy:
            raise ValueError('Delete the records that use these pins first: ' + ', '.join(busy))
        if list(c['pins']) != pins and c.get('pin_names'):
            c['pin_names'] = {}
            changes.append('pin names cleared')
        c['pins'] = {v: c['pins'].get(v) for v in pins}
        changes.append('pins=' + ','.join(pins))
    if package is not None and package != c.get('package', ''):
        changes.append(f'package {c.get("package", "")!r}->{package!r}'); c['package'] = str(package)
    if kind is not None and kind != c['kind']:
        changes.append(f'kind {c["kind"]!r}->{kind!r}'); c['kind'] = str(kind)
    if mark is not None and mark != c['mark']:
        changes.append(f'mark {c["mark"]!r}->{mark!r}'); c['mark'] = str(mark)
    if new_ref is not None and new_ref.strip().upper() != ref:
        new, *_ = _check_part(new_ref, c['side'], c['x'], c['y'], list(c['pins']))
        if new in p['parts']:
            raise ValueError('Reference already used')
        p['parts'] = {(new if k == ref else k): v for k, v in p['parts'].items()}
        for rec in p['connections'] + p['measurements']:
            _rewrite_ref(rec, ref, new)
        changes.append(f'ref {ref}->{new}'); ref = new
    if changes:
        log(p, 'edit_part', f'{ref}: ' + '; '.join(changes))
    return ref


def move_part(p, ref, x, y):
    c = p['parts'][ref]
    _check_part(ref, c['side'], x, y, list(c['pins']))
    c['x'], c['y'] = finite(x), finite(y)
    log(p, 'move_part', f'{ref} -> ({c["x"]:.5f}, {c["y"]:.5f})')


def set_pin_position(p, ref, pin, pos):
    c = p['parts'].get(ref)
    if not c or pin not in c['pins']:
        raise ValueError('Unknown pin')
    if pos is not None:
        pos = [finite(pos[0]), finite(pos[1])]
        if not all(0 <= v <= 1 for v in pos):
            raise ValueError('Coordinates outside image')
    c['pins'][pin] = pos
    log(p, 'set_pin_position', f'{ref}:{pin} -> {pos}')


def endpoints(p):
    return [f'{ref}:{pin}' for ref, c in p['parts'].items() for pin in c['pins']]


# --- connections ----------------------------------------------------------

def find_connection(p, cid):
    for e in p['connections']:
        if e['id'] == cid:
            return e
    raise ValueError('Unknown connection id')


def add_connection(p, a, b, state, evidence, source='manual'):
    ends = set(endpoints(p))
    if a == b or a not in ends or b not in ends or state not in STATES or source not in SOURCES:
        raise ValueError('Invalid connection')
    if not str(evidence).strip():
        raise ValueError('Record evidence or reason')
    if source != 'manual' and state == 'electrical':
        raise ValueError('AI or imported proposals cannot be recorded as verified; record them as candidates')
    if state == 'electrical':
        raise ValueError('Record the link as a candidate (visual, inferred or unknown) first, then verify it with '
                         'Change evidence state: linked unpowered readings or a documented source, and a named reviewer')
    if any({e['a'], e['b']} == {a, b} for e in p['connections']):
        raise ValueError('Connection already exists; remove or edit it first')
    e = {'id': new_id(), 'a': a, 'b': b, 'state': state, 'evidence': str(evidence), 'source': source,
         'created': now(), 'history': [], 'verification': None, 'quarantine': None}
    p['connections'].append(e)
    log(p, 'add_connection', f'{e["id"]} {a}-{b} {state} ({source}): {evidence}')
    return e['id']


def set_connection_state(p, cid, state, evidence, measurement_ids=(), reviewer='', evidence_type=None, reference='',
                         exception='', path_inspected=False):
    """Explicit, human-initiated reclassification with mandatory evidence.

    measurement_ids link supporting readings between the same two endpoints.
    Moving to 'electrical' (or re-verifying a quarantined record) goes through
    verification.build_record(): structured evidence, unpowered resistance or
    continuity readings within the policy, or a documented authoritative source,
    plus a named reviewer. Nothing else can create verified connectivity."""
    e = find_connection(p, cid)
    if state not in STATES:
        raise ValueError('Invalid evidence state')
    if not str(evidence).strip():
        raise ValueError('Record the evidence for this change')
    measurement_ids = [str(x) for x in measurement_ids]
    for mid in measurement_ids:
        m = find_measurement(p, mid)
        if {m['a'], m['b']} != {e['a'], e['b']}:
            raise ValueError('Linked measurement is between different endpoints')
        if m.get('retracted'):
            raise ValueError(f'Reading {mid} was retracted and cannot be linked')
    record = None
    if state == 'electrical':
        if evidence_type is None:
            evidence_type = 'documentation' if str(reference).strip() and not measurement_ids else 'measurement'
        record = verification.build_record(p, e['a'], e['b'], evidence_type, measurement_ids, reviewer, evidence, reference,
                                           exception, path_inspected, time=now())
    if state == e['state'] and not (state == 'electrical' and e.get('quarantine')):
        return
    h = {'time': now(), 'from': e['state'], 'to': state, 'evidence': str(evidence), 'measurements': list(measurement_ids)}
    if record:
        h['verification'] = record
    if str(reviewer).strip():
        h['reviewer'] = str(reviewer).strip()
    was = 'quarantined' if e.get('quarantine') else e['state']
    e['history'].append(h)
    e['verification'] = record
    e['quarantine'] = None
    log(p, 'set_connection_state', f'{cid} {e["a"]}-{e["b"]} {was} -> {state}: {evidence}'
        + (f' [{record["type"]}, reviewer {record["reviewer"]}, readings {",".join(measurement_ids) or "-"}]' if record else ''))
    e['state'] = state


def quarantine_connection(p, e, reason):
    """Take a verified record out of the verified graph without deleting or rewriting it."""
    if e.get('quarantine'):
        return
    e['quarantine'] = {'time': now(), 'reason': str(reason)[:1000]}
    log(p, 'quarantine_connection', f'{e["id"]} {e["a"]}-{e["b"]}: {reason}')


def delete_connection(p, cid):
    e = find_connection(p, cid)
    p['connections'].remove(e)
    log(p, 'delete_connection', f'{cid} {e["a"]}-{e["b"]} was {e["state"]}')


# --- measurements ---------------------------------------------------------

def _check_measurement(ends, a, b, mode, conditions, power_state, source):
    if a not in ends or b not in ends or a == b or not str(conditions).strip():
        raise ValueError('Two distinct endpoints and conditions required')
    if mode not in MEASUREMENT_MODES:
        raise ValueError('Unknown measurement mode')
    if power_state not in POWER_STATES or source not in ('manual', 'import'):
        raise ValueError('Invalid power state or source')
    if mode in UNPOWERED_ONLY and power_state == 'powered':
        raise ValueError(f'{mode} readings are only valid on an unpowered, discharged board; disconnect power first')


def add_measurement(p, a, b, mode, value, unit, conditions, power_state='unknown', instrument='', source='manual', raw=None):
    _check_measurement(set(endpoints(p)), a, b, mode, conditions, power_state, source)
    value = finite(value)
    verification.check_unit(mode, value, unit)
    m = dict(id=new_id(), a=a, b=b, mode=mode, value=value, unit=str(unit).strip(), conditions=str(conditions), created=now(),
             power_state=power_state, instrument=str(instrument), source=source, raw=raw, retracted=None)
    p['measurements'].append(m)
    log(p, 'add_measurement', f'{m["id"]} {a}-{b} {mode} {m["value"]} {unit} [{power_state}] ({source}); {conditions}')
    return m['id']


def retract_measurement(p, mid, reason):
    """Mark a reading as wrong (probe slipped, wrong pins, meter fault) without deleting it.

    A retracted reading no longer counts as evidence; verified links that relied
    on it are quarantined until they are re-verified."""
    m = find_measurement(p, mid)
    if not str(reason).strip():
        raise ValueError('Give the reason for retracting this reading')
    if m.get('retracted'):
        raise ValueError('Reading already retracted')
    m['retracted'] = {'time': now(), 'reason': str(reason).strip()}
    log(p, 'retract_measurement', f'{mid} {m["a"]}-{m["b"]}: {reason}')
    for e in p['connections']:
        if is_verified(e) and mid in ((e.get('verification') or {}).get('measurements') or []):
            quarantine_connection(p, e, f'supporting reading {mid} was retracted: {reason}')


def find_measurement(p, mid):
    for m in p['measurements']:
        if m['id'] == mid:
            return m
    raise ValueError('Unknown measurement id')


# --- images ---------------------------------------------------------------

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def record_image(p, side, folder, filename, width, height, original_name=''):
    if side not in SIDES or Path(filename).name != filename:
        raise ValueError('Unsafe project image path')
    path = Path(folder) / filename
    p['images'][side] = filename
    p['image_meta'][side] = {'sha256': sha256_file(path), 'width': int(width), 'height': int(height),
                             'original_name': Path(original_name).name, 'imported': now()}
    if 'calibration' in p and p['calibration'].pop(side, None):
        log(p, 'calibration_invalidated', f'{side} image replaced')
    if 'landmarks' in p:
        for lm in p['landmarks']:
            lm[side] = None
        _invalidate_registration(p, f'{side} image replaced')
    log(p, 'import_image', f'{side} {filename} sha256={p["image_meta"][side]["sha256"]} from {Path(original_name).name}')


def backfill_image_meta(p, folder, side, width, height):
    """Record hash and size for an image imported by an older version (no invalidation)."""
    name = p['images'][side]
    p['image_meta'][side] = {'sha256': sha256_file(Path(folder) / name), 'width': int(width), 'height': int(height),
                             'original_name': '', 'imported': None}
    log(p, 'backfill_image_meta', f'{side} {name} sha256={p["image_meta"][side]["sha256"]} {width}x{height}')


def verify_images(p, folder):
    """Return a list of human-readable problems with stored source images."""
    problems = []
    for side, name in p['images'].items():
        path = Path(folder) / name
        meta = p['image_meta'].get(side)
        if not path.is_file():
            problems.append(f'{side}: {name} missing')
        elif meta and meta.get('sha256') and sha256_file(path) != meta['sha256']:
            problems.append(f'{side}: {name} changed since import (SHA-256 mismatch)')
    return problems


# --- landmarks, calibration and registration --------------------------------

def _norm_point(pos):
    if pos is None:
        return None
    x, y = finite(pos[0]), finite(pos[1])
    if not (0 <= x <= 1 and 0 <= y <= 1):
        raise ValueError('Coordinates outside image')
    return [x, y]


def _invalidate_registration(p, why):
    if p.get('registration'):
        p['registration'] = None
        log(p, 'registration_invalidated', why)


def add_landmark(p, label, front=None, back=None):
    label = str(label).strip()
    if not label or len(label) > 40:
        raise ValueError('Landmark label required (e.g. mounting hole, via near U1 pin 1)')
    lm = {'id': new_id(), 'label': label, 'front': _norm_point(front), 'back': _norm_point(back)}
    p['landmarks'].append(lm)
    log(p, 'add_landmark', f'{lm["id"]} {label}')
    return lm['id']


def set_landmark(p, lid, side, pos):
    if side not in SIDES:
        raise ValueError('Invalid side')
    for lm in p['landmarks']:
        if lm['id'] == lid:
            lm[side] = _norm_point(pos)
            log(p, 'set_landmark', f'{lid} {lm["label"]} {side} -> {lm[side]}')
            _invalidate_registration(p, 'landmark moved')
            return
    raise ValueError('Unknown landmark')


def delete_landmark(p, lid):
    before = len(p['landmarks'])
    p['landmarks'] = [lm for lm in p['landmarks'] if lm['id'] != lid]
    if len(p['landmarks']) == before:
        raise ValueError('Unknown landmark')
    log(p, 'delete_landmark', lid)
    _invalidate_registration(p, 'landmark deleted')


def image_size(p, side):
    meta = p['image_meta'].get(side) or {}
    w, h = meta.get('width'), meta.get('height')
    if not w or not h:
        raise ValueError(f'Image size for {side} side unknown; import or re-open the {side} photo')
    return int(w), int(h)


def to_px(p, side, pos):
    w, h = image_size(p, side)
    return (pos[0] * w, pos[1] * h)


def to_norm(p, side, px):
    w, h = image_size(p, side)
    return (px[0] / w, px[1] / h)


def set_calibration(p, side, a, b, distance_mm):
    """Scale from two image points a known physical distance apart (e.g. connector pitch, caliper measurement)."""
    a, b = _norm_point(a), _norm_point(b)
    d = finite(distance_mm)
    if d <= 0:
        raise ValueError('Distance must be positive')
    pa, pb = to_px(p, side, a), to_px(p, side, b)
    px = math.hypot(pa[0] - pb[0], pa[1] - pb[1])
    if px < 5:
        raise ValueError('Calibration points must be at least 5 pixels apart; use the longest known distance available')
    p['calibration'][side] = {'mm_per_px': d / px, 'a': a, 'b': b, 'distance_mm': d, 'pixels': px, 'time': now()}
    log(p, 'set_calibration', f'{side}: {d} mm over {px:.1f} px = {d/px:.5f} mm/px')
    return d / px


def mm_per_px(p, side):
    c = p['calibration'].get(side)
    if c:
        return c['mm_per_px']
    r = p.get('registration')
    # Derive the other side's scale through the registration if only one side is calibrated.
    if r and side == 'back' and 'front' in p['calibration']:
        return p['calibration']['front']['mm_per_px'] * r['scale']
    if r and side == 'front' and 'back' in p['calibration']:
        return p['calibration']['back']['mm_per_px'] / r['scale']
    return None


def compute_registration(p, model='similarity'):
    """Fit a back-image -> front-image pixel transform from paired landmarks and quantify its error."""
    pairs = [lm for lm in p['landmarks'] if lm['front'] and lm['back']]
    src = [to_px(p, 'back', lm['back']) for lm in pairs]
    dst = [to_px(p, 'front', lm['front']) for lm in pairs]
    a = geometry.assess(src, dst, model)
    reg = {'model': model, 'matrix': a['matrix'], 'n': len(pairs), 'rms_px': a['rms'], 'max_px': a['max'],
           'loo_rms_px': a['loo_rms'], 'mirrored': a['mirrored'], 'scale': a['scale'], 'rotation_deg': a['rotation_deg'],
           'residuals': {lm['id']: r for lm, r in zip(pairs, a['residuals'])}, 'time': now()}
    mm = mm_per_px(dict(p, registration=None), 'front')
    reg['rms_mm'] = reg['rms_px'] * mm if mm else None
    reg['loo_rms_mm'] = reg['loo_rms_px'] * mm if mm and reg['loo_rms_px'] is not None else None
    p['registration'] = reg
    log(p, 'compute_registration', f'{model} n={reg["n"]} rms={reg["rms_px"]:.2f}px max={reg["max_px"]:.2f}px loo={reg["loo_rms_px"]} mirrored={reg["mirrored"]}')
    return reg


def map_point(p, from_side, to_side, pos):
    """Map a normalised point between sides using the registration. Returns None if unavailable."""
    if from_side == to_side:
        return list(pos)
    r = p.get('registration')
    if not r:
        return None
    m = r['matrix'] if from_side == 'back' else geometry.invert(r['matrix'])
    return list(to_norm(p, to_side, geometry.apply(m, to_px(p, from_side, pos))))


def set_view(p, side, rotation=None, mirror=None):
    v = p['view'][side]
    if rotation is not None:
        if rotation % 90:
            raise ValueError('Rotation must be a multiple of 90 degrees')
        v['rotation'] = int(rotation) % 360
    if mirror is not None:
        v['mirror'] = bool(mirror)


# --- graph ----------------------------------------------------------------

def graph(p):
    parent = {a: a for a in endpoints(p)}

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for e in p['connections']:
        if is_verified(e):
            parent[root(e['a'])] = root(e['b'])
    conflicts = [e for e in p['connections'] if e['state'] == 'rejected' and root(e['a']) == root(e['b'])]
    if conflicts:
        c = conflicts[0]
        raise ValueError(f'Conflicting rejected connection inside verified net: {c["a"]} - {c["b"]} ({c["evidence"]})')
    # A transitive join is only as good as its weakest link: an unpowered reading that shows an open
    # circuit between two members of one verified net means at least one verified link is wrong.
    opens = [m for m in p.get('measurements', []) if m['a'] in parent and m['b'] in parent
             and root(m['a']) == root(m['b']) and verification.indicates_open(m)]
    if opens:
        m = opens[0]
        raise ValueError(f'Conflicting reading inside verified net: {m["a"]} - {m["b"]} measured {m["value"]} {m["unit"]} unpowered '
                         f'(reading {m["id"]}); re-measure the links of this net or retract the wrong reading')
    groups = defaultdict(list)
    for a in parent:
        groups[root(a)].append(a)
    return {f'N{i:03}': sorted(v) for i, v in enumerate(sorted([v for v in groups.values() if len(v) > 1], key=lambda v: sorted(v)), 1)}


CHECKS = {
    'visual': 'Board unpowered and discharged: measure resistance {a} to {b} (both probe points exactly on the pads), then inspect the copper path end to end. '
              'A low reading through a component, inductor or zero-ohm link is not direct copper; record what you saw.',
    'inferred': 'No visible path yet. Look for the trace/via on both sides (use the registered overlay), then measure {a} to {b} unpowered. '
                'Keep it inferred or mark unknown if inconclusive.',
    'unknown': 'Previously inconclusive. Try a different method: inspect under magnification, check for vias under parts, or measure {a} to {b} '
               'with the board unpowered and discharged; record conditions.',
}


def verification_queue(p):
    """Ordered work list: contradictions first, then unverified records (visual, unknown, inferred), then
    located pins with no records. Each item carries existing readings and a safe next check."""
    items = []
    try:
        graph(p)
    except ValueError as e:
        items.append({'priority': 0, 'kind': 'contradiction', 'title': 'Contradiction in verified graph', 'detail': str(e),
                      'check': 'Stop. Re-measure the links in this net unpowered and reconcile before adding more verified links.'})
    readings = defaultdict(list)
    for m in p['measurements']:
        if m.get('retracted'):
            continue
        readings[frozenset((m['a'], m['b']))].append(m)
    order = {'visual': 1, 'unknown': 2, 'inferred': 3}
    for e in p['connections']:
        if e['state'] == 'electrical' and e.get('quarantine'):
            items.append({'priority': 0.5, 'kind': 'quarantined', 'id': e['id'], 'a': e['a'], 'b': e['b'], 'state': e['state'], 'source': e['source'],
                          'title': f"{e['a']} ↔ {e['b']} (quarantined verified link)", 'detail': e['quarantine']['reason'],
                          'readings': [f"{m['mode']} {m['value']} {m['unit']} [{m['power_state']}]" for m in readings.get(frozenset((e['a'], e['b'])), [])],
                          'check': 'Not part of any verified net until re-verified. Board unpowered and discharged: measure '
                                   f"{e['a']} to {e['b']}, inspect the copper path, then re-verify with the reading and your name, or reclassify it."})
        if e['state'] in order:
            rs = readings.get(frozenset((e['a'], e['b'])), [])
            items.append({'priority': order[e['state']] + (0.5 if e['source'] in ('ai', 'vision') else 0), 'kind': 'connection', 'id': e['id'],
                          'a': e['a'], 'b': e['b'], 'state': e['state'], 'source': e['source'],
                          'title': f"{e['a']} ↔ {e['b']} ({STATE_LABELS[e['state']]}{', ' + e['source'] if e['source'] != 'manual' else ''})",
                          'readings': [f"{m['mode']} {m['value']} {m['unit']} [{m['power_state']}]" for m in rs],
                          'check': CHECKS[e['state']].format(a=e['a'], b=e['b'])})
    touched = {x for e in p['connections'] for x in (e['a'], e['b'])}
    for ref, c in p['parts'].items():
        for pin, pos in c['pins'].items():
            a = f'{ref}:{pin}'
            if pos and a not in touched:
                items.append({'priority': 4, 'kind': 'unresolved', 'a': a, 'title': f'{a} has no connection records',
                              'check': 'Trace visible copper from this pad on both sides; record candidates (visual/inferred) or mark it unknown.'})
    return sorted(items, key=lambda i: (i['priority'], i['title']))


SUPPLY_WORDS = ('VCC', 'VDD', 'VIN', 'VBAT', 'VBUS', 'V+', '3V3', '5V', '12V', 'VOUT', 'VREG', 'AVDD', 'DVDD', 'VSYS')
GROUND_WORDS = ('GND', 'VSS', 'AGND', 'DGND', 'PGND', 'GROUND', 'V-')
OHM_SCALE = {'mΩ': 1e-3, 'mohm': 1e-3, 'Ω': 1, 'ohm': 1, 'ohms': 1, 'kΩ': 1e3, 'kohm': 1e3, 'MΩ': 1e6, 'Mohm': 1e6, 'MOhm': 1e6}


def _rail(name):
    n = name.upper().rstrip('?')
    if any(n == w or n.startswith(w) for w in GROUND_WORDS):
        return 'ground'
    if any(n == w or n.startswith(w) for w in SUPPLY_WORDS):
        return 'supply'
    return None


def erc(p):
    """Engineering rule checks on the reconstruction. Returns [{severity, code, message, items}]."""
    out = []
    try:
        nets = graph(p)
    except ValueError as e:
        return [{'severity': 'error', 'code': 'contradiction', 'message': str(e), 'items': []}]
    for n, members in nets.items():
        rails = {}
        for a in members:
            ref, pin = a.split(':', 1)
            c = p['parts'][ref]; label = pin_label(c, pin)
            r = _rail(label) if label else None
            if r:
                rails.setdefault(r, []).append(f'{a}={label}')
        if 'ground' in rails and 'supply' in rails:
            confirmed = not any(x.endswith('?') for v in rails.values() for x in v)
            out.append({'severity': 'error' if confirmed else 'warning', 'code': 'supply_to_ground',
                        'message': f'{n} joins ground and supply pins: possible short, wrong pinout or wrong identification', 'items': rails['ground'] + rails['supply']})
        refs = [a.split(':', 1)[0] for a in members]
        for ref in sorted({r for r in refs if refs.count(r) > 1}):
            out.append({'severity': 'warning', 'code': 'part_pins_joined', 'message': f'{n} connects several pins of {ref} (legitimate for some parts; check)',
                        'items': [a for a in members if a.startswith(ref + ':')]})
    meas = {m['id']: m for m in p['measurements']}
    for e in p['connections']:
        if not is_verified(e):
            if e['state'] == 'electrical':
                out.append({'severity': 'warning', 'code': 'quarantined_link', 'items': [e['a'], e['b']],
                            'message': f"{e['a']}-{e['b']} is quarantined and not in any net: {e['quarantine']['reason']}"})
            continue
        rec = e.get('verification') or {}
        if rec.get('exception'):
            out.append({'severity': 'warning', 'code': 'verified_by_exception', 'items': [e['a'], e['b']],
                        'message': f"Verified link {e['a']}-{e['b']} relies on a reviewed exception ({rec['exception'][:120]}); "
                                   "re-measure with a 4-wire or low-ohm method when possible"})
    verified = {a for v in nets.values() for a in v}
    for ref, c in p['parts'].items():
        ident = c.get('identification') or {}
        loose = [f'{ref}:{pin}' for pin in c['pins'] if f'{ref}:{pin}' not in verified]
        if ident.get('status') == 'confirmed' and loose:
            out.append({'severity': 'info', 'code': 'unresolved_pins', 'message': f'{ref} ({ident["mpn"]}) has unresolved pins', 'items': loose})
        if ident.get('status') == 'candidate':
            out.append({'severity': 'info', 'code': 'unconfirmed_identity', 'message': f'{ref} identification {ident["mpn"]} is a candidate', 'items': [ref]})
    order = {'error': 0, 'warning': 1, 'info': 2}
    return sorted(out, key=lambda i: order[i['severity']])


def connectivity_report(p):
    """Every connection record grouped by evidence class, plus unresolved endpoints."""
    nets = graph(p)
    verified = {a for v in nets.values() for a in v}
    by_state = {s: [] for s in STATES}
    quarantined = []
    for e in p['connections']:
        row = {k: e[k] for k in ('id', 'a', 'b', 'evidence', 'source')}
        if e['state'] == 'electrical' and e.get('quarantine'):
            quarantined.append(dict(row, reason=e['quarantine']['reason']))
        else:
            by_state[e['state']].append(row)
    return {'verified_nets': nets, 'candidates_and_unknowns': by_state, 'quarantined': quarantined,
            'unresolved_endpoints': [a for a in endpoints(p) if a not in verified],
            'note': 'Only electrical (verified) records that meet the verification policy form nets. Visual, inferred and unknown '
                    'records are unverified; quarantined records were verified before but their evidence does not hold.'}


# --- schema validation & migration ---------------------------------------

def migrate(data):
    """Upgrade older project dictionaries to the current schema, in place copies."""
    data = json.loads(json.dumps(data))
    v = data.get('version')
    if v == 1:
        for e in data.get('connections', []):
            e.setdefault('id', new_id()); e.setdefault('source', 'manual'); e.setdefault('created', None); e.setdefault('history', [])
        for m in data.get('measurements', []):
            m.setdefault('id', new_id()); m.setdefault('created', None)
        data.setdefault('image_meta', {})
        data.setdefault('audit', []).append({'time': now(), 'action': 'migrate', 'detail': 'schema 1 -> 2'})
        data['version'] = v = 2
    if v == 2:
        data.setdefault('landmarks', []); data.setdefault('calibration', {}); data.setdefault('registration', None)
        data.setdefault('view', {s: {'rotation': 0, 'mirror': False} for s in SIDES})
        data.setdefault('audit', []).append({'time': now(), 'action': 'migrate', 'detail': 'schema 2 -> 3'})
        data['version'] = v = 3
    if v == 3:
        for c in data.get('parts', {}).values():
            c.setdefault('package', ''); c.setdefault('identification', None); c.setdefault('pin_names', {}); c.setdefault('bbox', None)
        data.setdefault('audit', []).append({'time': now(), 'action': 'migrate', 'detail': 'schema 3 -> 4'})
        data['version'] = v = 4
    if v == 4:
        for m in data.get('measurements', []):
            m.setdefault('mode', 'other')
            if m['mode'] not in MEASUREMENT_MODES:
                m['mode'] = 'other'
            # Older records stored power state only in free text; do not guess it.
            m.setdefault('power_state', 'unknown'); m.setdefault('instrument', ''); m.setdefault('source', 'manual'); m.setdefault('raw', None)
        data.setdefault('audit', []).append({'time': now(), 'action': 'migrate', 'detail': 'schema 4 -> 5'})
        data['version'] = v = 5
    if v == 5:
        data.setdefault('proposals', [])
        data.setdefault('audit', []).append({'time': now(), 'action': 'migrate', 'detail': 'schema 5 -> 6'})
        data['version'] = v = 6
    if v == 6:
        data.setdefault('diagnosis', [])
        data.setdefault('audit', []).append({'time': now(), 'action': 'migrate', 'detail': 'schema 6 -> 7'})
        data['version'] = v = 7
    if v == 7:
        # Schema 8: structured verification records. Existing verified links keep their state and history but get no
        # record; validate() then QUARANTINES them (out of the verified graph, listed for re-verification). Nothing is promoted.
        for e in data.get('connections', []):
            if isinstance(e, dict):
                e.setdefault('verification', None); e.setdefault('quarantine', None)
        for m in data.get('measurements', []):
            if isinstance(m, dict):
                m.setdefault('retracted', None)
        data.setdefault('audit', []).append({'time': now(), 'action': 'migrate', 'detail': 'schema 7 -> 8 (verified links without a '
                                             'structured verification record will be quarantined for re-verification)'})
        data['version'] = v = 8
    if v != SCHEMA_VERSION:
        raise ValueError(f'Unsupported project version: {v!r}')
    return data


def _check_history(e, meas):
    """Structural check of a connection's state-change history: dict entries, known states, an unbroken
    chain ending in the current state, and measurement references to existing readings between the same endpoints."""
    hist = e.get('history', [])
    if not isinstance(hist, list):
        raise ValueError(f'Connection {e.get("id")}: history must be a list')
    out = []
    for i, h in enumerate(hist):
        if not isinstance(h, dict) or h.get('from') not in STATES or h.get('to') not in STATES:
            raise ValueError(f'Connection {e["id"]}: history entry {i + 1} is malformed (unknown or missing states)')
        if i and out[-1]['to'] != h['from']:
            raise ValueError(f'Connection {e["id"]}: history is broken at entry {i + 1} ({out[-1]["to"]} then {h["from"]} -> {h["to"]})')
        if not str(h.get('evidence', '')).strip():
            raise ValueError(f'Connection {e["id"]}: history entry {i + 1} has no evidence')
        refs = h.get('measurements', [])
        if not isinstance(refs, list):
            raise ValueError(f'Connection {e["id"]}: history entry {i + 1} has malformed measurement references')
        for mid in refs:
            m = meas.get(mid)
            if m is None:
                raise ValueError(f'Connection {e["id"]}: history refers to unknown measurement {mid!r}')
            if {m['a'], m['b']} != {e['a'], e['b']}:
                raise ValueError(f'Connection {e["id"]}: history links measurement {mid} between different endpoints')
        out.append(json.loads(json.dumps(h)))
    if out and out[-1]['to'] != e['state']:
        raise ValueError(f'Connection {e["id"]}: history ends in {out[-1]["to"]} but the record is {e["state"]}')
    if out and e.get('source') != 'manual' and out[0]['from'] == 'electrical':
        raise ValueError(f'Connection {e["id"]}: an AI/imported/vision record cannot start as verified')
    return out


def validate(p):
    p = migrate(p)
    q = new_project(str(p['name']))
    for ref, c in p['parts'].items():
        r, pins, x, y = _check_part(ref, c['side'], c['x'], c['y'], list(c['pins']))
        if r != ref or ref in q['parts']:
            raise ValueError('Invalid component reference')
        part = _blank_part(c['kind'], c['mark'], c['side'], x, y, [])
        part['package'] = str(c.get('package', ''))
        ident = c.get('identification')
        if ident is not None:
            if not str(ident.get('mpn', '')).strip() or ident.get('status') not in ('candidate', 'confirmed') or ident.get('source') not in ID_SOURCES:
                raise ValueError('Invalid identification')
            if ident['status'] == 'confirmed' and not str(ident.get('evidence', '')).strip():
                raise ValueError('Confirmed identification without evidence')
            part['identification'] = dict(ident)
        if c.get('bbox') is not None:
            b = [finite(v) for v in c['bbox']]
            if len(b) != 4 or not all(0 <= v <= 1 for v in b):
                raise ValueError('Invalid component outline')
            part['bbox'] = b
        for pin, pos in c['pins'].items():
            if pos is not None:
                if len(pos) != 2 or any(not 0 <= finite(v) <= 1 for v in pos):
                    raise ValueError('Invalid pin position')
                pos = [float(pos[0]), float(pos[1])]
            part['pins'][pin] = pos
        names = c.get('pin_names') or {}
        if set(names) - set(part['pins']):
            raise ValueError('Pin names refer to unknown pins')
        part['pin_names'] = {k: {'name': str(v['name']), 'citation': v.get('citation')} for k, v in names.items()}
        q['parts'][ref] = part
    ends, pairs, ids = set(endpoints(q)), set(), set()
    mids = set()
    for m in p['measurements']:
        if not isinstance(m, dict) or not isinstance(m.get('id'), str) or not m['id'] or m['id'] in mids:
            raise ValueError('Invalid or duplicate measurement id')
        mids.add(m['id'])
        _check_measurement(ends, m['a'], m['b'], m['mode'], m['conditions'], m['power_state'], m['source'])
        ret = m.get('retracted')
        if ret is not None and (not isinstance(ret, dict) or not str(ret.get('reason', '')).strip()):
            raise ValueError('Invalid retraction record on a measurement')
        q['measurements'].append({'id': str(m['id']), 'a': m['a'], 'b': m['b'], 'mode': str(m['mode']), 'value': finite(m['value']),
                                  'unit': str(m['unit']), 'conditions': str(m['conditions']), 'created': m.get('created'),
                                  'power_state': m['power_state'], 'instrument': str(m.get('instrument', '')), 'source': m['source'], 'raw': m.get('raw'),
                                  'retracted': dict(ret) if ret else None})
    meas = {m['id']: m for m in q['measurements']}
    for e in p['connections']:
        if not isinstance(e, dict) or not isinstance(e.get('id'), str) or not e['id']:
            raise ValueError('Invalid connection record')
        pair = frozenset((e['a'], e['b']))
        if e['a'] == e['b'] or not pair <= ends or e['state'] not in STATES or e.get('source') not in SOURCES or not str(e['evidence']).strip() or pair in pairs or e['id'] in ids:
            raise ValueError('Invalid connection record')
        if e['source'] != 'manual' and e['state'] == 'electrical' and not e.get('history'):
            raise ValueError('Unreviewed AI/imported connection marked verified')
        history = _check_history(e, meas)
        pairs.add(pair); ids.add(e['id'])
        quarantine = e.get('quarantine')
        if quarantine is not None and (not isinstance(quarantine, dict) or not str(quarantine.get('reason', '')).strip()):
            raise ValueError('Invalid quarantine record')
        rec = e.get('verification')
        if rec is not None and not isinstance(rec, dict):
            raise ValueError('Invalid verification record')
        c = {'id': str(e['id']), 'a': e['a'], 'b': e['b'], 'state': e['state'], 'evidence': str(e['evidence']),
             'source': e['source'], 'created': e.get('created'), 'history': history,
             'verification': json.loads(json.dumps(rec)) if (rec and e['state'] == 'electrical') else None,
             'quarantine': dict(quarantine) if (quarantine and e['state'] == 'electrical') else None}
        if c['state'] == 'electrical' and not c['quarantine']:
            last = history[-1] if history else None
            why = verification.recheck(q, c)
            if why is None and (not last or last.get('to') != 'electrical' or last.get('verification') != rec):
                why = 'verification record does not match the record history'
            if why:
                quarantine_connection(q, c, why)
        q['connections'].append(c)
    for key in ('images', 'image_meta', 'notes', 'ai_reviews', 'calibration', 'registration'):
        q[key] = p.get(key, q[key])
    if not isinstance(p.get('audit', []), list):
        raise ValueError('Invalid notes, reviews or audit trail')
    q['audit'] = list(p.get('audit', [])) + q['audit']  # quarantine notes made above follow the existing trail
    pids = set()
    for pr in p.get('proposals', []):
        if pr['id'] in pids or pr.get('kind') not in PROPOSAL_KINDS or pr.get('status') not in PROPOSAL_STATUSES or not isinstance(pr.get('data'), dict):
            raise ValueError('Invalid AI proposal record')
        if pr['kind'] == 'connection' and pr['data'].get('state') not in AI_STATES:
            raise ValueError('AI connection proposal with a verified or invalid state')
        pids.add(pr['id']); q['proposals'].append(json.loads(json.dumps(pr)))
    for d in p.get('diagnosis', []):
        _check_diagnosis(d, {m['id'] for m in q['measurements']})
        q['diagnosis'].append(json.loads(json.dumps(d)))
    lids = set()
    for lm in p.get('landmarks', []):
        if lm['id'] in lids or not str(lm['label']).strip():
            raise ValueError('Invalid landmark')
        lids.add(lm['id'])
        q['landmarks'].append({'id': str(lm['id']), 'label': str(lm['label']), 'front': _norm_point(lm.get('front')), 'back': _norm_point(lm.get('back'))})
    for side in SIDES:
        v = p.get('view', {}).get(side, {})
        rot = int(v.get('rotation', 0))
        if rot not in (0, 90, 180, 270):
            raise ValueError('Invalid view rotation')
        q['view'][side] = {'rotation': rot, 'mirror': bool(v.get('mirror', False))}
    for side, c in q['calibration'].items():
        if side not in SIDES or not finite(c['mm_per_px']) > 0:
            raise ValueError('Invalid calibration')
    r = q['registration']
    if r is not None and (len(r['matrix']) != 2 or any(len(row) != 3 for row in r['matrix']) or not all(math.isfinite(float(v)) for row in r['matrix'] for v in row)):
        raise ValueError('Invalid registration matrix')
    for side, path in q['images'].items():
        if side not in SIDES or not isinstance(path, str) or Path(path).name != path or path in ('', '.', '..'):
            raise ValueError('Unsafe project image path')
    if not isinstance(q['notes'], str) or not isinstance(q['ai_reviews'], list) or not isinstance(q['audit'], list):
        raise ValueError('Invalid notes, reviews or audit trail')
    return q


# --- AI proposals (schema 6) ---------------------------------------------
# Structured suggestions parsed from an AI answer. They live apart from the
# evidence graph until a person accepts one; accepting a connection creates a
# record with source "ai" in a NON-verified class (visual / inferred / unknown).

PROPOSAL_KINDS = ('connection', 'identification', 'check')
PROPOSAL_STATUSES = ('pending', 'accepted', 'rejected')
AI_STATES = ('visual', 'inferred', 'unknown')


def add_proposal(p, kind, data, origin):
    if kind not in PROPOSAL_KINDS:
        raise ValueError('Unknown proposal kind')
    if kind == 'connection' and data.get('state') not in AI_STATES:
        raise ValueError('AI connection proposals must be visual, inferred or unknown')
    pr = {'id': new_id(), 'kind': kind, 'data': json.loads(json.dumps(data)), 'origin': dict(origin), 'status': 'pending',
          'created': now(), 'decided': None, 'note': '', 'result': None}
    p.setdefault('proposals', []).append(pr)
    return pr['id']


def find_proposal(p, pid):
    for pr in p.get('proposals', []):
        if pr['id'] == pid:
            return pr
    raise ValueError('Unknown proposal')


def decide_proposal(p, pid, accept, note=''):
    """Accept (apply as an unverified candidate) or reject a pending AI proposal."""
    pr = find_proposal(p, pid)
    if pr['status'] != 'pending':
        raise ValueError('Proposal already decided')
    d, who = pr['data'], pr['origin'].get('label', 'AI')
    if accept:
        if pr['kind'] == 'connection':
            ev = f"{who}: {d.get('evidence') or 'no evidence given'}" + (f' | reviewer: {note}' if str(note).strip() else '')
            pr['result'] = add_connection(p, d['a'], d['b'], d['state'], ev, source='ai')
        elif pr['kind'] == 'identification':
            set_identification(p, d['ref'], d['mpn'], package=d.get('package', ''), source='ai',
                               note=f"{who}: {d.get('evidence', '')}" + (f' | reviewer: {note}' if str(note).strip() else ''))
            pr['result'] = d['ref']
    pr['status'] = 'accepted' if accept else 'rejected'
    pr['decided'] = now(); pr['note'] = str(note)
    log(p, 'proposal_' + pr['status'], f"{pid} {pr['kind']} {json.dumps(d, ensure_ascii=False)[:200]} from {who}" + (f': {note}' if note else ''))


# --- diagnosis log (schema 7) ---------------------------------------------
# Protocol step 8: keep symptom, observed readings, alternative causes and the
# next SAFE check apart; hazardous equipment needs an explicit acknowledgement
# that qualified procedures apply. Studio never suggests voltages, injection,
# rework settings or substitutions.

HAZARDS = ('low-voltage', 'mains', 'high-voltage', 'battery-pack', 'unknown')
SAFETY_GATE = ('This equipment class can cause injury, fire or death. Work only under qualified procedures '
               '(isolation, discharge, PPE, current-limited supply where appropriate). Studio does not provide live-probing instructions.')
DIAG_STATUS = ('open', 'resolved', 'abandoned')


def _check_diagnosis(d, meas_ids):
    if not str(d.get('symptom', '')).strip() or d.get('hazard') not in HAZARDS or d.get('status') not in DIAG_STATUS:
        raise ValueError('Diagnosis entry needs a symptom, a hazard class and a valid status')
    if d['hazard'] != 'low-voltage' and not d.get('safety_ack'):
        raise ValueError('Hazardous equipment: acknowledge that qualified procedures apply')
    if set(d.get('observations', [])) - meas_ids:
        raise ValueError('Diagnosis refers to unknown measurements')


def add_diagnosis(p, symptom, hazard, observations=(), hypotheses=(), next_check='', safety_ack=False):
    d = {'id': new_id(), 'time': now(), 'symptom': str(symptom).strip(), 'hazard': hazard, 'safety_ack': bool(safety_ack),
         'observations': list(observations), 'hypotheses': [str(h).strip() for h in hypotheses if str(h).strip()],
         'next_check': str(next_check).strip(), 'status': 'open', 'outcome': '', 'history': []}
    _check_diagnosis(d, {m['id'] for m in p['measurements']})
    p.setdefault('diagnosis', []).append(d)
    log(p, 'add_diagnosis', f"{d['id']} [{hazard}] {d['symptom'][:120]}")
    return d['id']


def update_diagnosis(p, did, status=None, outcome=None, next_check=None, observations=None):
    d = next((x for x in p.get('diagnosis', []) if x['id'] == did), None)
    if d is None:
        raise ValueError('Unknown diagnosis entry')
    before = {k: d[k] for k in ('status', 'outcome', 'next_check', 'observations')}
    if status is not None: d['status'] = status
    if outcome is not None: d['outcome'] = str(outcome).strip()
    if next_check is not None: d['next_check'] = str(next_check).strip()
    if observations is not None: d['observations'] = list(observations)
    try:
        _check_diagnosis(d, {m['id'] for m in p['measurements']})
        if d['status'] == 'resolved' and not d['outcome']:
            raise ValueError('Record the verified outcome (before/after readings, functional test) to resolve')
    except ValueError:
        d.update(before); raise
    d['history'].append({'time': now(), 'from': before, 'status': d['status']})
    log(p, 'update_diagnosis', f"{did} {d['status']}: {d['outcome'][:120]}")


# --- persistence ----------------------------------------------------------

def _atomic_write(path, text):
    """Write a complete new file next to the target, flush it to disk, then atomically replace the target."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix='.' + path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class RevisionConflict(RuntimeError):
    """project.json changed on disk since the caller loaded it (another window, the web UI or a script)."""

    def __init__(self, expected, actual):
        super().__init__('project.json was changed by another program after it was opened here; reload it '
                         '(your unsaved changes can be kept as a separate copy) or choose to replace it')
        self.expected, self.actual = expected, actual


ANY_REVISION = object()  # save() without a compare-and-swap check (scripts, first save of a new folder)


def project_lock(folder, timeout=30.0):
    """OS-level lock shared by every Studio process that writes this project (desktop, web UI, CLI)."""
    from . import locking
    return locking.file_lock(Path(folder) / 'project.json', timeout=timeout)


def save(p, folder, expected_revision=ANY_REVISION, lock_timeout=30.0):
    """Validate and save atomically under the project lock. Returns the new revision.

    expected_revision: the file_revision() the caller loaded (None = the file must not exist yet). If the file on
    disk no longer has that revision, RevisionConflict is raised and nothing is written (compare-and-swap)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps(validate(p), indent=2, ensure_ascii=False)
    with project_lock(folder, lock_timeout):
        current = file_revision(folder)
        if expected_revision is not ANY_REVISION and current != expected_revision:
            raise RevisionConflict(expected_revision, current)
        for stale in folder.glob('.project.json.*.tmp'):  # left by a crashed writer; we hold the lock, so none is live
            try:
                stale.unlink()
            except OSError:
                pass
        target = folder / 'project.json'
        if target.is_file():
            _atomic_write(folder / 'project.json.bak', target.read_text(encoding='utf-8'))
        _atomic_write(target, text)
        return file_revision(folder)


def file_revision(folder):
    """SHA-256 of the saved project.json, or None. Used to detect edits by another program (web UI, second window)."""
    path = Path(folder) / 'project.json'
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def load_with_revision(folder):
    """(project, revision) read consistently under the project lock."""
    with project_lock(folder):
        path = Path(folder) / 'project.json'
        if path.stat().st_size > MAX_PROJECT_BYTES:
            raise ValueError('project.json is larger than the supported limit')
        raw = path.read_bytes()
    return validate(json.loads(raw.decode('utf-8'))), hashlib.sha256(raw).hexdigest()


def load(folder):
    path = Path(folder) / 'project.json'
    if path.stat().st_size > MAX_PROJECT_BYTES:
        raise ValueError('project.json is larger than the supported limit')
    return validate(json.loads(path.read_text(encoding='utf-8')))


def _csv_text(heads, rows):
    import io
    b = io.StringIO()
    w = csv.writer(b)
    w.writerow(heads)
    # Neutralise spreadsheet formula injection.
    w.writerows([["'" + x if isinstance(x, str) and x.startswith(('=', '+', '-', '@', '\t', '\r')) else x for x in row] for row in rows])
    return '﻿' + b.getvalue()


class ExportResult(dict):
    """The verified nets (a dict, as before v0.12) plus what the bundle declares about itself."""
    boardview_complete = True
    boardview_omitted = 0
    audit_ok = None
    manifest = None


def export(p, folder, overwrite=False, revision=None, boardview_mode='incomplete', run_kicad=False):
    """Build every export in a staging folder, audit it against the verified graph, write a manifest with checksums,
    then publish. Refuses to overwrite unless asked.

    revision: the file_revision() of the saved project this export was made from (None = unsaved state; the manifest
    then records only the content hash). boardview_mode 'complete' refuses an export that would omit any pin."""
    folder = Path(folder)
    existing = [n for n in EXPORT_FILES if (folder / n).exists()]
    if existing and not overwrite:
        raise FileExistsError('Export folder already contains ' + ', '.join(existing) + '; choose an empty folder or confirm overwrite')
    p = validate(p)
    nets = graph(p)
    lookup = {a: n for n, v in nets.items() for a in v}
    out = {}
    out['verified-netlist.json'] = json.dumps({'schema': SCHEMA_VERSION, 'nets': nets,
                                               'unconnected_or_unresolved': [a for a in endpoints(p) if a not in lookup],
                                               'disclaimer': 'Verified (electrical) records only. Not a manufacturing package.'}, indent=2)
    out['connectivity-report.json'] = json.dumps(connectivity_report(p), indent=2, ensure_ascii=False)
    ident = lambda c, k: (c['identification'] or {}).get(k, '')
    out['components.csv'] = _csv_text(['ref', 'kind', 'mark', 'package', 'mpn_candidate', 'identification_status', 'side', 'x', 'y', 'pins', 'pin_names'],
                                      [[r, c['kind'], c['mark'], c['package'], ident(c, 'mpn'), ident(c, 'status') or 'unidentified', c['side'], c['x'], c['y'],
                                        ' '.join(c['pins']), ' '.join(f'{k}={pin_label(c, k)}' for k in c['pins'] if pin_label(c, k))] for r, c in p['parts'].items()])
    out['connections.csv'] = _csv_text(['id', 'a', 'b', 'state', 'state_label', 'source', 'evidence'],
                                       [[e['id'], e['a'], e['b'], e['state'], state_label(e), e['source'], e['evidence']] for e in p['connections']])
    out['measurements.csv'] = _csv_text(['id', 'a', 'b', 'mode', 'value', 'unit', 'power_state', 'instrument', 'source', 'conditions'],
                                        [[m[k] for k in ['id', 'a', 'b', 'mode', 'value', 'unit', 'power_state', 'instrument', 'source', 'conditions']] for m in p['measurements']])
    # A readable net-labelled drawing; generic boxes do not assert component pin functions.
    esc = lambda x: html.escape(str(x))
    y, body = 70, []
    for r, c in p['parts'].items():
        h = max(70, 32 + 22 * len(c['pins']))
        body.append(f'<rect x="30" y="{y}" width="220" height="{h}" rx="5" fill="#e9f2ed" stroke="#24664c"/><text x="42" y="{y+19}" font-weight="bold">{esc(r)} — {esc(c["mark"] or c["kind"])}</text>')
        for i, pin in enumerate(c['pins']):
            py = y + 37 + 22 * i
            n = lookup.get(f'{r}:{pin}')
            nm = pin_label(c, pin)
            body.append(f'<text x="50" y="{py+4}">Pin {esc(pin)}{(" " + esc(nm)) if nm else ""}</text><path d="M250 {py} H290" stroke="{("#24664c" if n else "#b47c24")}"/><text x="300" y="{py+4}">{esc(n or "UNRESOLVED")}</text>')
        y += h + 25
    out['schematic.svg'] = (f'<svg xmlns="http://www.w3.org/2000/svg" width="760" height="{y+30}" viewBox="0 0 760 {y+30}"><rect width="760" height="100%" fill="white"/>'
                            f'<g font-family="sans-serif" font-size="13" fill="#182c25"><text x="30" y="25" font-size="18" font-weight="bold">{esc(p["name"])}</text>'
                            f'<text x="30" y="45">Verified net labels only — generic pin blocks; not manufacturing-ready.</text>{"".join(body)}</g></svg>')
    # KiCad XML netlist exchange (not a native editable schematic).
    import xml.etree.ElementTree as ET
    root = ET.Element('export', version='D')
    comps = ET.SubElement(root, 'components')
    for r, c in p['parts'].items():
        comp = ET.SubElement(comps, 'comp', ref=r)
        ET.SubElement(comp, 'value').text = c['mark'] or c['kind']
        if c['package']:
            ET.SubElement(comp, 'footprint').text = c['package']
    ns = ET.SubElement(root, 'nets')
    for i, (n, ls) in enumerate(nets.items(), 1):
        el = ET.SubElement(ns, 'net', code=str(i), name=n)
        for a in ls:
            r, pin = a.split(':', 1)
            ET.SubElement(el, 'node', ref=r, pin=pin)
    out['verified.net'] = "<?xml version='1.0' encoding='utf-8'?>\n" + ET.tostring(root, encoding='unicode')
    out['project-snapshot.json'] = json.dumps(p, indent=2, ensure_ascii=False)
    from . import kicad_sch, boardview, export_audit
    out['schematic.kicad_sch'] = kicad_sch.schematic(p, project_name='schematic')[0]
    out['boardview.brd'], bv_manifest = boardview.export_brd(p, boardview_mode)
    out['boardview-manifest.json'] = boardview.manifest_json(bv_manifest)
    out['erc-report.json'] = json.dumps(erc(p), indent=2, ensure_ascii=False)
    from . import report
    out['report.html'], an = report.build(p)
    out['analysis.json'] = json.dumps(an, indent=2, ensure_ascii=False)
    audit = export_audit.audit(p, out, run_kicad=run_kicad)
    out['export-audit.json'] = json.dumps(audit, indent=2, ensure_ascii=False)
    from . import __version__
    content = json.dumps(p, sort_keys=True, ensure_ascii=False).encode('utf-8')
    manifest = {'format': 'pcb-studio-export-bundle/1', 'studio_version': __version__, 'schema': SCHEMA_VERSION, 'created': now(),
                'project_revision': revision, 'project_content_sha256': hashlib.sha256(content).hexdigest(),
                'saved_state': revision is not None,
                'source_photos': {s: (p['image_meta'].get(s) or {}).get('sha256') for s in p['images']},
                'counts': {'verified_nets': len(nets), 'endpoints': len(endpoints(p)),
                           'unresolved_endpoints': sum(1 for a in endpoints(p) if a not in lookup),
                           'unverified_records': sum(1 for e in p['connections'] if not is_verified(e)),
                           'quarantined_records': sum(1 for e in p['connections'] if e['state'] == 'electrical' and not is_verified(e))},
                'boardview': {'mode': boardview_mode, 'complete': bv_manifest['complete'],
                              'omitted_parts': len(bv_manifest['omitted_parts']), 'omitted_pins': len(bv_manifest['omitted_pins'])},
                'validation': {'export_audit_ok': audit['ok'], 'failed_checks': [c['name'] for c in audit['checks'] if c['ok'] is False]},
                'files': {n: {'sha256': hashlib.sha256(out[n].encode('utf-8')).hexdigest(), 'bytes': len(out[n].encode('utf-8'))}
                          for n in EXPORT_FILES if n != 'export-manifest.json'},
                'disclaimer': 'Exports contain verified (electrical) connectivity only and are not a manufacturing package.'}
    out['export-manifest.json'] = json.dumps(manifest, indent=2, ensure_ascii=False)
    _publish(folder, out)
    res = ExportResult(nets)
    res.boardview_complete = bv_manifest['complete']
    res.boardview_omitted = len(bv_manifest['omitted_parts']) + len(bv_manifest['omitted_pins'])
    res.audit_ok = audit['ok']
    res.manifest = manifest
    return res


def _publish(folder, out):
    """Write the bundle to a staging folder next to the target, then publish it.

    A new or empty target folder is replaced by the staged folder in one rename (atomic). Otherwise each file is
    replaced atomically and export-manifest.json is written LAST, so a bundle whose manifest checksums match is complete."""
    folder = Path(folder)
    folder.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='.' + folder.name + '.staging-', dir=folder.parent))
    try:
        for name in EXPORT_FILES:
            with open(stage / name, 'w', encoding='utf-8', newline='') as f:
                f.write(out[name]); f.flush(); os.fsync(f.fileno())
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
        if not folder.exists():
            os.replace(stage, folder)
            return
        for name in EXPORT_FILES:
            if name != 'export-manifest.json':
                os.replace(stage / name, folder / name)
        os.replace(stage / 'export-manifest.json', folder / 'export-manifest.json')
    finally:
        if stage.exists():
            import shutil
            shutil.rmtree(stage, ignore_errors=True)


def verify_export(folder):
    """Re-check a published bundle: every file present with the checksum in export-manifest.json. Returns problems."""
    folder = Path(folder)
    try:
        man = json.loads((folder / 'export-manifest.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as e:
        return [f'export-manifest.json unreadable: {e}']
    problems = []
    for name, meta in man.get('files', {}).items():
        path = folder / name
        if not path.is_file():
            problems.append(f'{name} missing')
        elif hashlib.sha256(path.read_bytes()).hexdigest() != meta['sha256']:
            problems.append(f'{name} changed or incomplete (SHA-256 mismatch)')
    if not man.get('validation', {}).get('export_audit_ok'):
        problems.append('the export audit recorded failures: ' + ', '.join(man.get('validation', {}).get('failed_checks', [])))
    return problems
