"""Procedural synthetic PCB images with ground truth, for tests and benchmarks.

These are NOT real boards. They exercise detectors against known answers
(component footprints, vias, traces, silkscreen distractors, lighting
gradients, blur and noise). Real-board validation is still required.
"""
import random
from PIL import Image, ImageDraw, ImageFilter

MASKS = [(22, 96, 52), (18, 70, 40), (20, 50, 110), (25, 25, 28), (120, 25, 30), (200, 200, 195)]
BODY_DARK = [(28, 28, 30), (40, 40, 42), (55, 50, 48)]
BODY_PASSIVE = [(170, 140, 95), (35, 35, 35), (120, 100, 70)]
METAL = [(200, 200, 205), (205, 170, 90)]


def _overlaps(box, boxes, gap):
    x0, y0, x1, y1 = box
    return any(not (x1 + gap < b[0] or b[2] + gap < x0 or y1 + gap < b[1] or b[3] + gap < y0) for b in boxes)


def board(seed, size=(1200, 800), n_ic=(2, 5), n_passive=(6, 16)):
    """Return (RGB image, ground truth dict). Ground-truth boxes are pixel [x0, y0, x1, y1] footprints incl. terminals."""
    rnd = random.Random(seed)
    w, h = size
    mask = rnd.choice(MASKS)
    silk = (240, 240, 240) if sum(mask) < 400 else (20, 20, 20)
    im = Image.new('RGB', size, mask); d = ImageDraw.Draw(im)
    copper = tuple(min(255, int(c * 1.25 + 15)) for c in mask)
    # traces and vias first (under components)
    for _ in range(rnd.randint(15, 40)):
        x, y = rnd.randint(0, w), rnd.randint(0, h); pts = [(x, y)]
        for _ in range(rnd.randint(1, 4)):
            if rnd.random() < .5: x = min(w, max(0, x + rnd.randint(-300, 300)))
            else: y = min(h, max(0, y + rnd.randint(-200, 200)))
            pts.append((x, y))
        d.line(pts, fill=copper, width=rnd.randint(2, 6))
    vias = []
    for _ in range(rnd.randint(10, 30)):
        x, y, r = rnd.randint(10, w - 10), rnd.randint(10, h - 10), rnd.randint(4, 7)
        d.ellipse((x - r, y - r, x + r, y + r), fill=rnd.choice(METAL)); d.ellipse((x - r // 2, y - r // 2, x + r // 2, y + r // 2), fill=(15, 15, 15)); vias.append([x, y, r])
    boxes, kinds = [], []

    def place(bw, bh):
        for _ in range(200):
            x0, y0 = rnd.randint(20, w - bw - 20), rnd.randint(20, h - bh - 20)
            box = [x0, y0, x0 + bw, y0 + bh]
            if not _overlaps(box, boxes, 25):
                return box
        return None
    for _ in range(rnd.randint(*n_ic)):
        bw, bh = rnd.randint(60, 180), rnd.randint(50, 150); lead = rnd.randint(8, 14)
        box = place(bw + 2 * lead, bh + (2 * lead if rnd.random() < .5 else 0))
        if not box: continue
        quad = box[3] - box[1] > bh
        body = [box[0] + lead, box[1] + (lead if quad else 0), box[2] - lead, box[3] - (lead if quad else 0)]
        metal = rnd.choice(METAL); pitch = rnd.randint(9, 14)
        for yy in range(body[1] + 6, body[3] - 4, pitch):
            d.rectangle((box[0], yy, body[0] + 2, yy + pitch // 2), fill=metal); d.rectangle((body[2] - 2, yy, box[2], yy + pitch // 2), fill=metal)
        if quad:
            for xx in range(body[0] + 6, body[2] - 4, pitch):
                d.rectangle((xx, box[1], xx + pitch // 2, body[1] + 2), fill=metal); d.rectangle((xx, body[3] - 2, xx + pitch // 2, box[3]), fill=metal)
        d.rectangle(body, fill=rnd.choice(BODY_DARK))
        d.ellipse((body[0] + 5, body[1] + 5, body[0] + 11, body[1] + 11), fill=(70, 70, 72))
        d.text((body[0] + 10, (body[1] + body[3]) // 2 - 5), f'U{len(boxes)+1} {rnd.randint(100, 999)}', fill=(150, 150, 150))
        boxes.append(box); kinds.append('ic')
    for _ in range(rnd.randint(*n_passive)):
        horiz = rnd.random() < .5; L, W = rnd.randint(24, 48), rnd.randint(12, 24)
        bw, bh = (L, W) if horiz else (W, L)
        box = place(bw, bh)
        if not box: continue
        metal = rnd.choice(METAL); cap = max(4, L // 5)
        d.rectangle(box, fill=rnd.choice(BODY_PASSIVE))
        if horiz:
            d.rectangle((box[0], box[1], box[0] + cap, box[3]), fill=metal); d.rectangle((box[2] - cap, box[1], box[2], box[3]), fill=metal)
        else:
            d.rectangle((box[0], box[1], box[2], box[1] + cap), fill=metal); d.rectangle((box[0], box[3] - cap, box[2], box[3]), fill=metal)
        boxes.append(box); kinds.append('passive')
    # silkscreen distractors: outlines and labels near parts, plus free text
    for b, k in zip(boxes, kinds):
        if rnd.random() < .7:
            d.rectangle((b[0] - 6, b[1] - 6, b[2] + 6, b[3] + 6), outline=silk, width=2)
        d.text((b[0], max(0, b[1] - 18)), ('U' if k == 'ic' else rnd.choice('RCL')) + str(rnd.randint(1, 99)), fill=silk)
    for _ in range(rnd.randint(3, 10)):
        d.text((rnd.randint(0, w - 80), rnd.randint(0, h - 20)), rnd.choice(['REV A', 'GND', '+5V', 'TP3', 'J1', 'SW2', '2026-11']), fill=silk)
    # lighting gradient, blur, noise
    grad = Image.linear_gradient('L').resize(size).rotate(rnd.randint(0, 359))
    im = Image.composite(im, Image.blend(im, Image.new('RGB', size, (0, 0, 0)), .35), grad.point(lambda v: 128 + v // 2))
    im = im.filter(ImageFilter.GaussianBlur(rnd.uniform(.4, 1.2)))
    noise = Image.effect_noise(size, rnd.uniform(6, 14)).convert('RGB')
    im = Image.blend(im, noise, .06)
    return im, {'components': [{'box': b, 'kind': k} for b, k in zip(boxes, kinds)], 'vias': vias, 'seed': seed}


def routed_board(seed, size=(1200, 800), n_parts=(5, 9)):
    """Synthetic board with known nets for copper-connectivity benchmarks.

    Returns (image, truth) where truth = {'pins': {'U1:1': (x, y)}, 'nets': [[...]], 'bodies': [[x0,y0,x1,y1]], 'pad_radius': r}.
    Traces run under green/blue/red/black/white solder mask (lighter than the mask);
    distractor traces stop a few pixels short of pads; silkscreen and vias add clutter.
    """
    rnd = random.Random(seed)
    w, h = size
    mask = rnd.choice(MASKS)
    copper = tuple(min(255, int(c * 1.25 + 18)) for c in mask)
    silk = (240, 240, 240) if sum(mask) < 400 else (20, 20, 20)
    im = Image.new('RGB', size, mask); d = ImageDraw.Draw(im)
    pins, bodies, boxes = {}, [], []
    pad = 5
    for i in range(rnd.randint(*n_parts)):
        n = rnd.choice([2, 2, 3, 4, 6, 8]); pitch = 22
        bw, bh = (36, 24) if n <= 3 else (70, pitch * (n // 2) + 10)
        for _ in range(200):
            x0, y0 = rnd.randint(60, w - bw - 60), rnd.randint(60, h - bh - 60)
            box = [x0 - 30, y0 - 30, x0 + bw + 30, y0 + bh + 30]
            if not _overlaps(box, boxes, 10):
                break
        else:
            continue
        boxes.append(box); ref = f'U{i+1}'
        body = [x0, y0, x0 + bw, y0 + bh]; bodies.append(body)
        if n <= 3:
            pts = [(x0 - 8, y0 + bh // 2), (x0 + bw + 8, y0 + bh // 2), (x0 + bw // 2, y0 + bh + 8)][:n]
        else:
            pts = [(x0 - 8, y0 + 10 + pitch * k) for k in range(n // 2)] + [(x0 + bw + 8, y0 + 10 + pitch * k) for k in range(n // 2)]
        for k, (px, py) in enumerate(pts, 1):
            pins[f'{ref}:{k}'] = (px, py)
    names = list(pins)
    rnd.shuffle(names)
    nets, used = [], set()
    # Nets of 2-3 pins on different parts, routed as Manhattan paths between consecutive pins.
    for a in names:
        if a in used: continue
        others = [b for b in names if b not in used and b != a and b.split(':')[0] != a.split(':')[0]]
        if not others or rnd.random() < .25: continue
        group = [a] + rnd.sample(others, min(len(others), rnd.choice([1, 1, 2])))
        nets.append(group); used.update(group)
    width = rnd.randint(3, 6)
    # Same-layer copper cannot cross another net. Route each pin pair as an L shape that
    # keeps clearance from other nets' copper, pads and bodies; if neither L fits, the
    # connection is treated as routed on a hidden layer (not drawn) and is excluded from
    # visible_nets, which is what a surface-only method can at best recover.
    import numpy as np
    occ = Image.new('L', size, 0); od = ImageDraw.Draw(occ)
    clear = width + 8
    for body in bodies:
        od.rectangle((body[0] - 4, body[1] - 4, body[2] + 4, body[3] + 4), fill=255)
    net_of = {p: i for i, g in enumerate(nets) for p in g}
    for p, (px, py) in pins.items():
        od.rectangle((px - pad - 4, py - pad - 4, px + pad + 4, py + pad + 4), fill=255)
    visible_edges = []
    stub = {}
    for p, (px, py) in pins.items():
        cx = min(bodies, key=lambda b: abs((b[0] + b[2]) / 2 - px) + abs((b[1] + b[3]) / 2 - py))
        if px < cx[0]: stub[p] = (px - 18, py)
        elif px > cx[2]: stub[p] = (px + 18, py)
        else: stub[p] = (px, py + 18)
    for gi, group in enumerate(nets):
        for a, b in zip(group, group[1:]):
            (ax, ay), (bx, by) = pins[a], pins[b]
            sa, sb = stub[a], stub[b]
            # candidate routes: exit stubs away from the body, then an L or Z between the stub ends
            ex, ey = sa; fx, fy = sb
            routes = [[(ax, ay), sa, (fx, ey), sb, (bx, by)], [(ax, ay), sa, (ex, fy), sb, (bx, by)]]
            for _ in range(6):
                xm = rnd.randint(min(ex, fx), max(ex, fx)) if ex != fx else ex
                ym = rnd.randint(min(ey, fy), max(ey, fy)) if ey != fy else ey
                routes += [[(ax, ay), sa, (xm, ey), (xm, fy), sb, (bx, by)], [(ax, ay), sa, (ex, ym), (fx, ym), sb, (bx, by)]]
            arr_occ = np.array(occ)
            for route in routes:
                probe = Image.new('L', size, 0); pd = ImageDraw.Draw(probe)
                pd.line(route, fill=255, width=clear)
                # allow touching the two endpoint pads themselves
                for q in (a, b):
                    qx, qy = pins[q]; pd.rectangle((qx - pad - 5, qy - pad - 5, qx + pad + 5, qy + pad + 5), fill=0)
                if not (np.array(probe) & arr_occ).any():
                    d.line(route, fill=copper, width=width)
                    od.line(route, fill=255, width=width)
                    visible_edges.append((a, b)); break
    # distractors: traces ending 8-14 px short of an unused pad
    for a in [x for x in names if x not in used][:6]:
        px, py = pins[a]; gap = rnd.randint(pad + 8, pad + 14); L = rnd.randint(60, 200)
        dx = rnd.choice([-1, 1]); seg = [(px + dx * gap, py), (px + dx * (gap + L), py)]
        probe = Image.new('L', size, 0); ImageDraw.Draw(probe).line(seg, fill=255, width=width + 8)
        if not (np.array(probe) & np.array(occ)).any():
            d.line(seg, fill=copper, width=width); od.line(seg, fill=255, width=width)
    for _ in range(rnd.randint(5, 15)):
        x, y = rnd.randint(10, w - 10), rnd.randint(10, h - 10)
        if all(abs(x - px) > 30 or abs(y - py) > 30 for px, py in pins.values()):
            d.ellipse((x - 5, y - 5, x + 5, y + 5), fill=rnd.choice(METAL))
    for body in bodies:
        d.rectangle(body, fill=rnd.choice(BODY_DARK))
    for (px, py) in pins.values():
        d.rectangle((px - pad, py - pad, px + pad, py + pad), fill=rnd.choice(METAL))
    for body in bodies:
        if rnd.random() < .6:
            d.rectangle((body[0] - 16, body[1] - 6, body[2] + 16, body[3] + 6), outline=silk, width=1)
    for _ in range(rnd.randint(3, 8)):
        d.text((rnd.randint(0, w - 80), rnd.randint(0, h - 20)), rnd.choice(['GND', '+3V3', 'TP1', 'R12', 'C7']), fill=silk)
    grad = Image.linear_gradient('L').resize(size).rotate(rnd.randint(0, 359))
    im = Image.composite(im, Image.blend(im, Image.new('RGB', size, (0, 0, 0)), .3), grad.point(lambda v: 128 + v // 2))
    im = im.filter(ImageFilter.GaussianBlur(rnd.uniform(.4, 1.0)))
    im = Image.blend(im, Image.effect_noise(size, rnd.uniform(6, 12)).convert('RGB'), .05)
    parent = {p: p for p in pins}
    def root(x):
        while parent[x] != x: x = parent[x]
        return x
    for a, b in visible_edges:
        parent[root(a)] = root(b)
    groups = {}
    for p in pins: groups.setdefault(root(p), []).append(p)
    visible = [sorted(g) for g in groups.values() if len(g) > 1]
    return im, {'pins': pins, 'nets': nets, 'visible_nets': visible, 'bodies': bodies, 'pad_radius': pad, 'seed': seed}
