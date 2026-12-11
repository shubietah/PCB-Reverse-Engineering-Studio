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
