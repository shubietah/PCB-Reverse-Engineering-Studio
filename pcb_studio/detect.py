"""Component detection: proposals only, for the technician to accept or reject.

`propose_components` is a classical computer-vision baseline (no trained
weights): it finds compact regions that differ from the local solder-mask
colour after removing thin structures (traces, silkscreen, text). It finds
rectangular SMD/through-hole footprints but is weak on round parts, parts
whose colour matches the mask, and crowded boards. Precision/recall are
measured on synthetic boards (scripts/benchmark_detection.py); real-board
performance is unknown until benchmarked. A trained detector can be plugged
in later through the same proposal format (see docs/AI_TRAINING_PLAN.md).

Proposal format: {'box': [x0, y0, x1, y1] (pixels), 'score': 0..1, 'kind': str, 'detector': str}
"""
DETECTOR_NAME = 'classical-baseline-v1'


def _cv():
    try:
        import cv2, numpy as np
    except ImportError as e:  # pragma: no cover
        raise RuntimeError('Install the optional vision dependencies (requirements-vision.txt)') from e
    return cv2, np


def propose_components(rgb, min_size_px=None, max_side=1600, diff_threshold=22, fill_min=0.7, round_max=0.83):
    """rgb: HxWx3 uint8 array. min_size_px: smallest footprint side expected (default: 1% of the longer image side)."""
    cv2, np = _cv()
    h, w = rgb.shape[:2]
    scale = min(1.0, max_side / max(h, w))
    img = cv2.resize(rgb, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA) if scale < 1 else rgb
    min_px = (min_size_px or 0.01 * max(h, w)) * scale
    lab = cv2.cvtColor(img, cv2.COLOR_RGB2LAB).astype(np.float32)
    # Local solder-mask colour: median over a window ~1/4 of the board, computed on a
    # downsampled image so large dark ICs do not become "background".
    small = cv2.resize(img, (max(8, img.shape[1] // 8), max(8, img.shape[0] // 8)), interpolation=cv2.INTER_AREA)
    k = int(max(5, (max(small.shape[:2]) // 4) | 1))
    small_lab = cv2.cvtColor(small, cv2.COLOR_RGB2LAB)
    bg_small = np.dstack([cv2.medianBlur(small_lab[:, :, i], k) for i in range(3)])
    bg = cv2.resize(bg_small, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    diff = np.sqrt((lab[:, :, 0] - bg[:, :, 0]) ** 2 + (lab[:, :, 1] - bg[:, :, 1]) ** 2 + (lab[:, :, 2] - bg[:, :, 2]) ** 2)
    mask = (diff > diff_threshold).astype(np.uint8) * 255
    ko = max(3, int(round(min_px * 0.55)) | 1)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (ko, ko)))
    kc = max(3, int(round(min_px * 0.6)) | 1)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (kc, kc)))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    out = []
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if bw < min_px or bh < min_px * 0.45 and bw < min_px * 0.45:
            continue
        if min(bw, bh) < min_px * 0.45 or max(bw, bh) > 0.6 * max(img.shape[:2]):
            continue
        fill = area / float(bw * bh)
        if fill < fill_min:
            continue
        # Reject round blobs (vias, holes, fiducials). A rectangle's circularity
        # 4*pi*A/P^2 is at most pi/4 (square); a disc approaches 1.
        comp = np.pad((labels[y:y + bh, x:x + bw] == i).astype(np.uint8), 1)
        cnts, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        c = max(cnts, key=cv2.contourArea); per = cv2.arcLength(c, True)
        if per > 0 and 4 * np.pi * cv2.contourArea(c) / per ** 2 > round_max:
            continue
        aspect = max(bw, bh) / max(1, min(bw, bh))
        if aspect > 6:
            continue
        s = 1 / scale
        out.append({'box': [x * s, y * s, (x + bw) * s, (y + bh) * s], 'score': round(float(fill), 3),
                    'kind': 'component?', 'detector': DETECTOR_NAME})
    return sorted(out, key=lambda p: -p['score'])


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def match(proposals, truth, threshold=0.5):
    """Greedy one-to-one matching by IoU. Returns (tp, fp, fn)."""
    used = set(); tp = 0
    for p in sorted(proposals, key=lambda p: -p['score']):
        best, bi = 0.0, None
        for i, t in enumerate(truth):
            if i not in used:
                v = iou(p['box'], t)
                if v > best:
                    best, bi = v, i
        if best >= threshold:
            used.add(bi); tp += 1
    return tp, len(proposals) - tp, len(truth) - tp


def evaluate(seeds, threshold=0.5, **kw):
    """Precision/recall of the baseline on synthetic boards generated from `seeds`."""
    import numpy as np
    from . import synthetic
    TP = FP = FN = 0
    per_kind = {}
    for seed in seeds:
        im, gt = synthetic.board(seed)
        props = propose_components(np.array(im), **kw)
        tp, fp, fn = match(props, [c['box'] for c in gt['components']], threshold)
        TP += tp; FP += fp; FN += fn
        for kind in ('ic', 'passive'):
            boxes = [c['box'] for c in gt['components'] if c['kind'] == kind]
            t2, _, f2 = match(props, boxes, threshold)
            k = per_kind.setdefault(kind, [0, 0]); k[0] += t2; k[1] += f2
    prec = TP / (TP + FP) if TP + FP else 0.0
    rec = TP / (TP + FN) if TP + FN else 0.0
    return {'boards': len(list(seeds)), 'tp': TP, 'fp': FP, 'fn': FN, 'precision': prec, 'recall': rec,
            'recall_by_kind': {k: v[0] / (v[0] + v[1]) if v[0] + v[1] else None for k, v in per_kind.items()}, 'iou_threshold': threshold}
