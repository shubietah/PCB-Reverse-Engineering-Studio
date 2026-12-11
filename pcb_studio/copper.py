"""Visible-copper analysis: proposes VISUAL connection candidates between located pins.

Finds traces visible through solder mask (same hue as the mask, lighter) and
reports pins whose pads touch the same continuous copper region. This sees
only the photographed surface: inner layers, traces under components, and
connections through vias to the other side are not detected. Every result is a
candidate (state 'visual', source 'vision') for the verification queue; it never
creates verified connectivity.
"""
from collections import defaultdict

ALGORITHM = 'copper-surface-v1'


def _cv():
    try:
        import cv2, numpy as np
    except ImportError as e:  # pragma: no cover
        raise RuntimeError('Install the optional vision dependencies (requirements-vision.txt)') from e
    return cv2, np


def copper_mask(rgb, exclude_boxes=(), l_min=8, l_max=45, ab_tol=14, margin=4, close_px=3, open_px=3):
    """Binary mask of covered copper. exclude_boxes: component bodies (pixels) to blank out."""
    cv2, np = _cv()
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.int16)
    small = cv2.resize(rgb, (max(8, rgb.shape[1] // 8), max(8, rgb.shape[0] // 8)), interpolation=cv2.INTER_AREA)
    k = int(max(5, (max(small.shape[:2]) // 4) | 1))
    sl = cv2.cvtColor(small, cv2.COLOR_RGB2LAB)
    bg = cv2.resize(np.dstack([cv2.medianBlur(sl[:, :, i], k) for i in range(3)]), (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR).astype(np.int16)
    dl = np.abs(lab[:, :, 0] - bg[:, :, 0])
    # Copper under mask is a moderately lighter (or, on white mask, darker) shade of the
    # mask colour. Much larger steps are exposed metal, silkscreen or component bodies.
    brighter = (dl > l_min) & (dl < l_max)
    hue = (np.abs(lab[:, :, 1] - bg[:, :, 1]) < ab_tol) & (np.abs(lab[:, :, 2] - bg[:, :, 2]) < ab_tol)
    m = (brighter & hue).astype(np.uint8) * 255
    # Remove hairlines (blurred silkscreen edges) thinner than real traces.
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((open_px, open_px), np.uint8))
    # Bridge thin occlusions (silkscreen printed across a trace) without spanning real clearances.
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((close_px, close_px), np.uint8))
    for x0, y0, x1, y1 in exclude_boxes:
        m[max(0, int(y0) - margin):int(y1) + margin, max(0, int(x0) - margin):int(x1) + margin] = 0
    return m


def visual_links(rgb, pins_px, pad_radius=6, exclude_boxes=(), min_region_px=40, **kw):
    """pins_px: {'U1:1': (x, y)} pixel positions on this image.

    Returns {'links': [{'a', 'b', 'region', 'region_px'}], 'regions': {pin: region}, 'algorithm': ...}.
    Pins are linked when their pad neighbourhoods touch the same copper region.
    """
    cv2, np = _cv()
    m = copper_mask(rgb, exclude_boxes, **kw)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    h, w = m.shape
    touch = {}
    # Blur makes the pad's bright edge spill a few pixels onto the trace; search slightly beyond the pad.
    r = int(max(3, round(pad_radius * 1.6 + 3)))
    yy, xx = np.ogrid[-r:r + 1, -r:r + 1]
    disk = xx * xx + yy * yy <= r * r
    for name, (x, y) in pins_px.items():
        x, y = int(round(x)), int(round(y))
        x0, x1, y0, y1 = max(0, x - r), min(w, x + r + 1), max(0, y - r), min(h, y + r + 1)
        if x0 >= x1 or y0 >= y1:
            continue
        win = labels[y0:y1, x0:x1][disk[(y0 - (y - r)):(y1 - (y - r)), (x0 - (x - r)):(x1 - (x - r))]]
        regs = {int(v) for v in np.unique(win) if v and stats[v, cv2.CC_STAT_AREA] >= min_region_px}
        if regs:
            touch[name] = regs
    by_region = defaultdict(list)
    for name, regs in touch.items():
        for rg in regs:
            by_region[rg].append(name)
    links, seen = [], set()
    for rg, names in by_region.items():
        names = sorted(names)
        # chain consecutive pins: n-1 links describe one region without a quadratic number of records
        for a, b in zip(names, names[1:]):
            key = frozenset((a, b))
            if key not in seen:
                seen.add(key); links.append({'a': a, 'b': b, 'region': rg, 'region_px': int(stats[rg, cv2.CC_STAT_AREA])})
    return {'links': links, 'regions': {k: sorted(v) for k, v in touch.items()}, 'algorithm': ALGORITHM}


def evaluate(seeds, **kw):
    """Pairwise pin-connectivity precision/recall and false joins on synthetic routed boards,
    scored against the connections visible on the photographed surface (visible_nets)."""
    import itertools
    import numpy as np
    from . import synthetic
    TP = FP = FN = 0; false_join_boards = 0
    for seed in seeds:
        im, t = synthetic.routed_board(seed)
        res = visual_links(np.array(im), t['pins'], t['pad_radius'], t['bodies'], **kw)
        # transitive closure of proposed links = proposed groups
        parent = {p: p for p in t['pins']}
        def root(a):
            while parent[a] != a: a = parent[a]
            return a
        for l in res['links']:
            parent[root(l['a'])] = root(l['b'])
        groups = defaultdict(list)
        for p in t['pins']: groups[root(p)].append(p)
        pred = {frozenset(x) for g in groups.values() for x in itertools.combinations(sorted(g), 2)}
        true = {frozenset(x) for g in t['visible_nets'] for x in itertools.combinations(sorted(g), 2)}
        tp = len(pred & true); TP += tp; FP += len(pred - true); FN += len(true - pred)
        false_join_boards += bool(pred - true)
    n = len(list(seeds))
    return {'boards': n, 'true_pairs': TP, 'false_pairs': FP, 'missed_pairs': FN,
            'precision': TP / (TP + FP) if TP + FP else None, 'recall': TP / (TP + FN) if TP + FN else None,
            'boards_with_false_join': false_join_boards, 'algorithm': ALGORITHM}
