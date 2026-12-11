"""Boardview exchange in the text BRD format read by OpenBoardView.

Export: parts and located pins in board coordinates (front-photo frame, Y up),
in mils when the front side is calibrated, otherwise in photo pixels. Back-side
parts are mapped into the front frame through the registration. Every pin's
net is its VERIFIED net; pins without a verified net get a unique
"UNRESOLVED_<ref>_<pin>" net so no false connection is implied.

Import: parses the same text format (not the obfuscated variant) into parts,
pins and nets. BRD pins carry no numbers, so pins are numbered 1..n in file order.
"""
from . import core

MAX_BYTES = 50 * 1024 * 1024
MM_TO_MIL = 1000 / 25.4


def export_brd(p):
    p = core.validate(p)
    nets = core.graph(p)
    net_of = {a: n for n, v in nets.items() for a in v}
    meta = p['image_meta'].get('front') or {}
    W, H = meta.get('width') or 10000, meta.get('height') or 10000
    mm = core.mm_per_px(p, 'front') if meta else None
    scale = mm * MM_TO_MIL if mm else 1.0
    units = 'mil' if mm else ('px' if meta else 'normalised x10000')
    notes = []

    def board_xy(side, pos):
        if side == 'back':
            q = core.map_point(p, 'back', 'front', pos) if p.get('registration') else None
            if q is None:
                return None
            pos = q
        return int(round(pos[0] * W * scale)), int(round((1 - pos[1]) * H * scale))
    parts, pins = [], []
    for ref, c in p['parts'].items():
        center = board_xy(c['side'], (c['x'], c['y']))
        if center is None:
            notes.append(f'{ref}: back side without registration, omitted'); continue
        for i, (pin, pos) in enumerate(c['pins'].items()):
            xy = board_xy(c['side'], pos) if pos else None
            if xy is None:
                xy = (center[0] + 10 * i, center[1])  # unlocated pin: stacked near the part centre
            net = net_of.get(f'{ref}:{pin}') or f'UNRESOLVED_{ref}_{pin}'
            pins.append((xy, len(parts) + 1, net))
        parts.append((ref, 10 if c['side'] == 'back' else 5, len(pins)))
    outline = [(0, 0), (int(W * scale), 0), (int(W * scale), int(H * scale)), (0, int(H * scale))]
    lines = ['str_length:', '', 'var_data:', f'{len(outline)} {len(parts)} {len(pins)} 0', 'Format:']
    lines += [f'{x} {y}' for x, y in outline]
    lines += ['Parts:'] + [f'{ref} {t} {end}' for ref, t, end in parts]
    lines += ['Pins:'] + [f'{x} {y} -99 {part} {net}' for (x, y), part, net in pins]
    lines += ['Nails:', '']
    return '\n'.join(lines), {'units': units, 'parts': len(parts), 'pins': len(pins), 'notes': notes}


def parse_brd(text):
    """Parse BRD text into {'parts': [{name, side, pins: [{n, x, y, net}]}], 'nets': {net: [REF:n]}}."""
    if len(text) > MAX_BYTES:
        raise ValueError('Boardview file too large')
    if 'str_length:' not in text or 'var_data:' not in text:
        raise ValueError('Not a text BRD boardview (encoded/binary variants are not supported)')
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
    nets = {}
    for x, y, part, net in pins:
        if not 1 <= part <= len(parts):
            raise ValueError('Pin refers to an unknown part')
        pt = parts[part - 1]; n = len(pt['pins']) + 1
        pt['pins'].append({'n': str(n), 'x': x, 'y': y, 'net': net})
        if net:
            nets.setdefault(net, []).append(f"{pt['name']}:{n}")
    return {'parts': parts, 'nets': {k: sorted(v) for k, v in nets.items() if len(v) > 1}}
