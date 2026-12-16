"""Regenerate the synthetic two-sided demo board (original, illustrative data only).

Usage: python scripts/make_demo_board.py [output_folder]

Writes front.png, back.png and ground_truth.json. The back photo is simulated
as taken from the other side: mirrored, rotated, scaled and offset relative
to the front photo, so registration accuracy can be measured against a known
transform. This is NOT a real PCB and NOT a physical measurement.
"""
import json, math, sys
from pathlib import Path
from PIL import Image, ImageDraw

BOARD_MM = (66.0, 42.0)
FRONT_PX_PER_MM = 20.0
BACK = {'px_per_mm': 18.0, 'rotation_deg': 4.0, 'offset_px': (70.0, 40.0), 'size': (1340, 900)}
HOLES = [(3.0, 3.0), (63.0, 3.0), (63.0, 39.0), (3.0, 39.0)]
PINS_MM = [(15.0, 13.2), (15.0, 15.6), (28.2, 20.4), (37.8, 20.4), (33.0, 24.9), (51.0, 13.2), (51.0, 15.6)]
VIAS = [(20.0, 20.0), (40.0, 30.0), (50.0, 10.0), (12.0, 33.0), (33.0, 8.0)]


def front_px(pt):
    return (pt[0] * FRONT_PX_PER_MM, pt[1] * FRONT_PX_PER_MM)


def back_px(pt):
    """Board mm (front frame) -> back photo pixel. Viewing the back mirrors X."""
    x, y = BOARD_MM[0] - pt[0], pt[1]
    a = math.radians(BACK['rotation_deg']); s = BACK['px_per_mm']
    return (s * (x * math.cos(a) - y * math.sin(a)) + BACK['offset_px'][0], s * (x * math.sin(a) + y * math.cos(a)) + BACK['offset_px'][1])


def norm(pt, size):
    return [pt[0] / size[0], pt[1] / size[1]]


def draw_side(size, to_px, scale, front, parts):
    im = Image.new('RGB', size, (18, 40, 30)); d = ImageDraw.Draw(im)
    outline = [to_px(p) for p in [(0, 0), (BOARD_MM[0], 0), BOARD_MM, (0, BOARD_MM[1])]]
    d.polygon(outline, fill=(20, 95, 55), outline=(200, 200, 160))
    copper = (190, 150, 70)
    for h in HOLES:
        x, y = to_px(h); r = 1.6 * scale; d.ellipse((x - r - 0.8 * scale, y - r - 0.8 * scale, x + r + 0.8 * scale, y + r + 0.8 * scale), fill=copper); d.ellipse((x - r, y - r, x + r, y + r), fill=(10, 10, 10))
    for v in VIAS:
        x, y = to_px(v); d.ellipse((x - .6 * scale, y - .6 * scale, x + .6 * scale, y + .6 * scale), fill=copper); d.ellipse((x - .25 * scale, y - .25 * scale, x + .25 * scale, y + .25 * scale), fill=(10, 10, 10))
    traces = [((15.0, 13.2), (28.2, 20.4)), ((37.8, 20.4), (51.0, 13.2))] if front else [((20.0, 20.0), (40.0, 30.0)), ((50.0, 10.0), (33.0, 8.0))]
    for a, b in traces:
        d.line([to_px(a), to_px(b)], fill=copper, width=max(1, int(.5 * scale)))
    if front:
        for name, (x, y), (w, h) in parts:
            pts = [to_px(p) for p in [(x - w / 2, y - h / 2), (x + w / 2, y - h / 2), (x + w / 2, y + h / 2), (x - w / 2, y + h / 2)]]
            d.polygon(pts, fill=(35, 35, 35), outline=(220, 220, 220)); d.text(to_px((x - w / 2 + .5, y - h / 2 - 2.2)), name, fill=(235, 235, 235))
        for px, py in PINS_MM:
            a, b = to_px((px - .5, py - .5)), to_px((px + .5, py + .5)); d.rectangle((a, b), fill=(205, 205, 205))
    else:
        d.text((20, size[1] - 30), 'BACK (synthetic)', fill=(235, 235, 235))
    return im


def main(out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    fsize = (int(BOARD_MM[0] * FRONT_PX_PER_MM), int(BOARD_MM[1] * FRONT_PX_PER_MM))
    parts = [('C1', (15.0, 14.4), (3.0, 4.0)), ('U1', (33.0, 20.4), (8.0, 5.0)), ('R1', (51.0, 14.4), (3.0, 4.0))]
    draw_side(fsize, front_px, FRONT_PX_PER_MM, True, parts).save(out / 'front.png', optimize=True)
    draw_side(BACK['size'], back_px, BACK['px_per_mm'], False, parts).save(out / 'back.png', optimize=True)
    feats = {f'hole{i+1}': h for i, h in enumerate(HOLES)}; feats.update({f'via{i+1}': v for i, v in enumerate(VIAS)})
    gt = {'note': 'Synthetic ground truth for registration tests; not a real board.',
          'board_mm': BOARD_MM, 'front': {'size': fsize, 'px_per_mm': FRONT_PX_PER_MM}, 'back': {'size': BACK['size'], **{k: v for k, v in BACK.items() if k != 'size'}},
          'features': {k: {'mm': v, 'front': norm(front_px(v), fsize), 'back': norm(back_px(v), BACK['size'])} for k, v in feats.items()}}
    (out / 'ground_truth.json').write_text(json.dumps(gt, indent=2), encoding='utf-8')
    make_project(out, gt)
    return gt


def make_project(out, gt):
    """Build the demo project with the current schema (requires the pcb_studio package)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from pcb_studio import core
    p = core.new_project('Synthetic training board')
    p['notes'] = 'Synthetic demo; all data illustrative. Not a real board or physical measurement.'
    for side in ('front', 'back'):
        w, h = gt[side]['size']; core.record_image(p, side, out, side + '.png', w, h, side + '.png')
    fw, fh = gt['front']['size']
    def n(mm): return [mm[0] * FRONT_PX_PER_MM / fw, mm[1] * FRONT_PX_PER_MM / fh]
    for ref, kind, (x, y), pins in [('C1', 'capacitor', (15.0, 14.4), {'1': (15.0, 13.2), '2': (15.0, 15.6)}),
                                    ('U1', 'unknown IC', (33.0, 20.4), {'1': (28.2, 20.4), '2': (37.8, 20.4), '3': (33.0, 24.9)}),
                                    ('R1', 'resistor', (51.0, 14.4), {'1': (51.0, 13.2), '2': (51.0, 15.6)})]:
        core.add_part(p, ref, kind, '', 'front', *n((x, y)), list(pins))
        for pin, mm in pins.items():
            core.set_pin_position(p, ref, pin, n(mm))
    cid = core.add_connection(p, 'C1:1', 'U1:1', 'visual', 'Synthetic illustration: continuous trace visible on front photo')
    mid = core.add_measurement(p, 'C1:1', 'U1:1', 'resistance', 0.1, 'Ω', 'SYNTHETIC fixture value, not a physical measurement', 'unpowered', 'synthetic')
    p['measurements'][-1]['id'] = mid = 'demo-m1'; p['measurements'][-1]['created'] = None
    core.set_connection_state(p, cid, 'electrical', 'Synthetic test fixture only; not physical measurement', [mid],
                              reviewer='synthetic fixture (no human review)', path_inspected=True)
    core.add_connection(p, 'U1:2', 'R1:1', 'visual', 'Synthetic illustration: continuous trace visible on front photo')
    core.add_connection(p, 'C1:2', 'R1:2', 'inferred', 'Synthetic candidate: no visible trace; topology guess only')
    core.add_connection(p, 'U1:3', 'C1:2', 'unknown', 'Synthetic example: path hidden under U1 body; not yet measured')
    for i in range(4):
        f = gt['features'][f'hole{i+1}']; core.add_landmark(p, f'Mounting hole {i+1}', f['front'], f['back'])
    f = gt['features']['via1']; core.add_landmark(p, 'Via near U1', f['front'], f['back'])
    h1, h2 = gt['features']['hole1'], gt['features']['hole2']
    core.set_calibration(p, 'front', h1['front'], h2['front'], h2['mm'][0] - h1['mm'][0])
    core.compute_registration(p, 'similarity')
    p['audit'] = [{'time': None, 'action': 'generated', 'detail': 'scripts/make_demo_board.py'}]
    for e in p['connections']:
        e['created'] = None
        for h in e['history']:
            h['time'] = None
        if e['verification']:
            e['verification']['time'] = None  # the same record object is referenced from the history entry
    p['image_meta']['front']['imported'] = p['image_meta']['back']['imported'] = None
    p['registration']['time'] = None; p['calibration']['front']['time'] = None
    ids = {}
    for i, e in enumerate(p['connections']):
        e['id'] = f'demo-c{i+1}'
    for i, lm in enumerate(p['landmarks']):
        ids[lm['id']] = f'demo-l{i+1}'; lm['id'] = ids[lm['id']]
    p['registration']['residuals'] = {ids[k]: v for k, v in p['registration']['residuals'].items()}
    core.save(p, out)


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / 'examples' / 'demo_board')
