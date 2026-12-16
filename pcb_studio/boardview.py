"""Boardview exchange in the text BRD format read by OpenBoardView, plus a companion manifest.

Export (export_brd): parts and LOCATED pins in board coordinates (front-photo
frame, origin bottom-left, Y up), in mils when the front side is calibrated,
otherwise in photo pixels. Back-side parts are mapped into the front frame
through the registration. Every pin's net is its VERIFIED net; pins without a
verified net get a unique "UNRESOLVED_<ref>_<pin>" net so no false connection
is implied.

Nothing is invented (v0.12, finding F02):
* a pin without a recorded position is NOT written; a back-side part without a
  registration is NOT written. Both are listed in the manifest's omissions;
* mode 'complete' refuses to export when anything would be omitted; mode
  'incomplete' writes what is known and declares itself incomplete.

BRD pins carry no pin numbers, so the companion manifest
(boardview-manifest.json) maps every BRD pin index to the original component
pin identifier (e.g. U1:A1, J3:GND, Q2:7) and records the coordinate frame,
calibration, registration error, source photo hash and the omissions. The
manifest is bound to the BRD text by its SHA-256.

Import (parse_brd): parses the same text format (not the obfuscated variant).
With a matching manifest, pins get their original identifiers back; without
one, pins can only be numbered 1..n in file order and the result says so
(pin_identity 'positional'), so callers never mistake that for real numbering.
"""
import hashlib, json
from . import core

MAX_BYTES = 50 * 1024 * 1024
MM_TO_MIL = 1000 / 25.4
MANIFEST_FORMAT = 'pcb-studio-boardview-manifest/1'
MODES = ('incomplete', 'complete')


def _sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def plan(p):
    """Where every part and pin would go, and what cannot be placed. Pure; no file output."""
    p = core.validate(p)
    nets = core.graph(p)
    net_of = {a: n for n, v in nets.items() for a in v}
    meta = p['image_meta'].get('front') or {}
    W, H = meta.get('width'), meta.get('height')
    mm = core.mm_per_px(p, 'front') if (W and H) else None
    scale = mm * MM_TO_MIL if mm else 1.0
    units = 'mil' if mm else 'px' if (W and H) else 'normalised x10000 (front photo size unknown; aspect ratio not preserved)'
    if not (W and H):
        W = H = 10000  # positions are still the recorded ones, expressed as fractions of the photo
    reg = p.get('registration')
    omitted_parts, omitted_pins, parts = [], [], []

    def board_xy(side, pos):
        if side == 'back':
            pos = core.map_point(p, 'back', 'front', pos)
        return int(round(pos[0] * W * scale)), int(round((1 - pos[1]) * H * scale))
    for ref, c in p['parts'].items():
        if c['side'] == 'back' and not reg:
            omitted_parts.append({'ref': ref, 'reason': 'back-side part and no front/back registration'})
            continue
        pins = []
        for pin, pos in c['pins'].items():
            if not pos:
                omitted_pins.append({'ref': ref, 'pin': pin, 'reason': 'pin position not recorded'})
                continue
            a = f'{ref}:{pin}'
            pins.append({'ref': ref, 'pin': pin, 'xy': board_xy(c['side'], pos), 'net': net_of.get(a) or f'UNRESOLVED_{ref}_{pin}',
                         'verified_net': a in net_of})
        if not pins:
            omitted_parts.append({'ref': ref, 'reason': 'no pin of this part has a recorded position'})
            continue
        parts.append({'ref': ref, 'side': c['side'], 'pins': pins})
    return {'nets': nets, 'units': units, 'parts': parts, 'omitted_parts': omitted_parts, 'omitted_pins': omitted_pins,
            'p': p, 'W': W, 'H': H, 'scale': scale, 'mm': mm, 'reg': reg}


def export_brd(p, mode='incomplete'):
    """Return (brd_text, manifest). mode 'complete' raises ValueError if any part or pin would be omitted."""
    if mode not in MODES:
        raise ValueError(f'Boardview mode must be one of {MODES}')
    pl = plan(p)
    complete = not pl['omitted_parts'] and not pl['omitted_pins']
    if mode == 'complete' and not complete:
        what = [f"{o['ref']}: {o['reason']}" for o in pl['omitted_parts']] + [f"{o['ref']}:{o['pin']}: {o['reason']}" for o in pl['omitted_pins']]
        raise ValueError('A complete boardview needs a position for every pin and a registration for back-side parts. Missing:\n- '
                         + '\n- '.join(what[:40]) + (f'\n- … {len(what) - 40} more' if len(what) > 40 else ''))
    p = pl['p']
    parts_lines, pins_lines, pin_map, part_map = [], [], [], []
    for pt in pl['parts']:
        first = len(pins_lines) + 1
        for q in pt['pins']:
            pins_lines.append(f"{q['xy'][0]} {q['xy'][1]} -99 {len(parts_lines) + 1} {q['net']}")
            pin_map.append({'brd_index': len(pins_lines), 'ref': q['ref'], 'pin': q['pin'], 'net': q['net'], 'verified_net': q['verified_net'],
                            'x': q['xy'][0], 'y': q['xy'][1], 'position': 'recorded' if pt['side'] == 'front' else 'recorded on back photo, mapped by registration'})
        parts_lines.append(f"{pt['ref']} {10 if pt['side'] == 'back' else 5} {len(pins_lines)}")
        part_map.append({'brd_index': len(parts_lines), 'ref': pt['ref'], 'side': pt['side'], 'first_pin': first, 'last_pin': len(pins_lines)})
    Wb, Hb = int(round(pl['W'] * pl['scale'])), int(round(pl['H'] * pl['scale']))
    outline = [(0, 0), (Wb, 0), (Wb, Hb), (0, Hb)]
    lines = ['str_length:', '', 'var_data:', f'{len(outline)} {len(parts_lines)} {len(pins_lines)} 0', 'Format:']
    lines += [f'{x} {y}' for x, y in outline]
    lines += ['Parts:'] + parts_lines + ['Pins:'] + pins_lines + ['Nails:', '']
    text = '\n'.join(lines)
    reg = pl['reg']
    meta = p['image_meta'].get('front') or {}
    manifest = {
        'format': MANIFEST_FORMAT, 'brd_file': 'boardview.brd', 'brd_sha256': _sha(text), 'mode': mode, 'complete': complete,
        'coordinate_frame': {'origin': 'front photo, bottom-left corner, Y up (outline = photo bounds, not the board edge)',
                             'units': pl['units'], 'calibrated': bool(pl['mm']), 'mm_per_px_front': pl['mm'],
                             'front_photo_sha256': meta.get('sha256'), 'front_photo_size_px': [meta['width'], meta['height']] if meta.get('width') else None},
        'registration': ({k: reg.get(k) for k in ('model', 'n', 'rms_px', 'max_px', 'loo_rms_px', 'rms_mm', 'loo_rms_mm', 'mirrored', 'time')}
                         if reg else None),
        'positions': 'Every written pin position was recorded by a person on a photo; none is estimated or generated.',
        'pin_numbers': 'BRD stores no pin numbers. Use "pins" below to map BRD pin index to the original pin identifier.',
        'parts': part_map, 'pins': pin_map,
        'omitted_parts': pl['omitted_parts'], 'omitted_pins': pl['omitted_pins'],
        'verified_nets': len(pl['nets']), 'unresolved_pins_written': sum(1 for x in pin_map if not x['verified_net']),
    }
    return text, manifest


def manifest_json(manifest):
    return json.dumps(manifest, indent=2, ensure_ascii=False)


def parse_brd(text, manifest=None):
    """Parse BRD text into {'parts': [{name, side, pins: [{n, x, y, net}]}], 'nets': {net: [REF:pin]}, 'pin_identity'}.

    With the export manifest (dict or JSON text) whose brd_sha256 matches, pins keep their original identifiers
    and part names; otherwise pins are numbered 1..n in file order and pin_identity is 'positional'."""
    if len(text) > MAX_BYTES:
        raise ValueError('Boardview file too large')
    if 'str_length:' not in text or 'var_data:' not in text:
        raise ValueError('Not a text BRD boardview (encoded/binary variants are not supported)')
    if isinstance(manifest, str):
        manifest = json.loads(manifest)
    if manifest is not None:
        if manifest.get('format') != MANIFEST_FORMAT:
            raise ValueError('Not a PCB Studio boardview manifest')
        if manifest.get('brd_sha256') != _sha(text):
            raise ValueError('The manifest belongs to a different boardview file (SHA-256 mismatch); pin identifiers cannot be restored')
    block, counts, parts, pins = None, None, [], []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        key = line.lower()
        if key in ('str_length:', 'var_data:', 'format:', 'parts:', 'pins:', 'nails:', 'pins1:', 'pins2:'):
            block = {'pins1:': 'parts:', 'pins2:': 'pins:'}.get(key, key); continue
        tok = line.split()
        try:
            if block == 'var_data:':
                counts = [int(v) for v in tok[:4]]
            elif block == 'parts:':
                t = int(tok[1])
                parts.append({'name': tok[0].upper(), 'side': 'back' if t == 2 or t >= 8 else 'front', 'end': int(tok[2]), 'pins': []})
            elif block == 'pins:':
                pins.append((int(tok[0]), int(tok[1]), int(tok[3]), tok[4] if len(tok) > 4 else ''))
        except (ValueError, IndexError) as e:
            raise ValueError(f'Malformed boardview line: {line[:80]}') from e
    if counts and (len(parts) != counts[1] or len(pins) != counts[2]):
        raise ValueError('Boardview counts do not match its contents')
    by_index = {}
    if manifest is not None:
        by_index = {int(x['brd_index']): x for x in manifest.get('pins', [])}
        if len(by_index) != len(pins):
            raise ValueError('Manifest pin table does not match the boardview')
        for i, pt in enumerate(parts, 1):
            mp = next((x for x in manifest.get('parts', []) if int(x['brd_index']) == i), None)
            if mp is None or mp['ref'].upper() != pt['name']:
                raise ValueError('Manifest part table does not match the boardview')
            pt['name'] = mp['ref']
    nets = {}
    for idx, (x, y, part, net) in enumerate(pins, 1):
        if not 1 <= part <= len(parts):
            raise ValueError('Pin refers to an unknown part')
        pt = parts[part - 1]
        if by_index:
            m = by_index[idx]
            if m['ref'] != pt['name']:
                raise ValueError(f'Manifest assigns BRD pin {idx} to {m["ref"]}, but the file assigns it to {pt["name"]}')
            n = str(m['pin'])
        else:
            n = str(len(pt['pins']) + 1)
        pt['pins'].append({'n': n, 'x': x, 'y': y, 'net': net})
        if net:
            nets.setdefault(net, []).append(f"{pt['name']}:{n}")
    return {'parts': parts, 'nets': {k: sorted(v) for k, v in nets.items() if len(v) > 1},
            'pin_identity': 'manifest' if by_index else 'positional',
            'omitted': {'parts': (manifest or {}).get('omitted_parts', []), 'pins': (manifest or {}).get('omitted_pins', [])},
            'complete': (manifest or {}).get('complete')}
