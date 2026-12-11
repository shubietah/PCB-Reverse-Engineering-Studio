"""Pure-Python 2-D transforms for board-side registration and calibration.

No NumPy dependency so the core stays installable with Pillow alone.
Matrices are 2x3 row-major [[a, b, tx], [c, d, ty]] mapping (x, y) -> (a x + b y + tx, c x + d y + ty).
"""
import math

IDENTITY = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
MIN_POINTS = {'similarity': 2, 'affine': 3}


def apply(m, pt):
    x, y = pt
    return (m[0][0] * x + m[0][1] * y + m[0][2], m[1][0] * x + m[1][1] * y + m[1][2])


def det(m):
    return m[0][0] * m[1][1] - m[0][1] * m[1][0]


def invert(m):
    d = det(m)
    if abs(d) < 1e-12:
        raise ValueError('Transform is not invertible')
    a, b, tx = m[0]; c, e, ty = m[1]
    ia, ib, ic, ie = e / d, -b / d, -c / d, a / d
    return [[ia, ib, -(ia * tx + ib * ty)], [ic, ie, -(ic * tx + ie * ty)]]


def compose(m2, m1):
    """Return m2 ∘ m1 (apply m1 first)."""
    a = [[m2[0][0], m2[0][1], m2[0][2]], [m2[1][0], m2[1][1], m2[1][2]], [0, 0, 1]]
    b = [[m1[0][0], m1[0][1], m1[0][2]], [m1[1][0], m1[1][1], m1[1][2]], [0, 0, 1]]
    r = [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(2)]
    return r


def scale_of(m):
    """Mean linear scale factor of the transform."""
    return math.sqrt(abs(det(m)))


def _check(src, dst, model):
    if model not in MIN_POINTS:
        raise ValueError('Unknown transform model')
    if len(src) != len(dst) or len(src) < MIN_POINTS[model]:
        raise ValueError(f'{model} registration needs at least {MIN_POINTS[model]} landmark pairs')
    pts = [(float(x), float(y)) for x, y in src] + [(float(x), float(y)) for x, y in dst]
    if not all(math.isfinite(v) for p in pts for v in p):
        raise ValueError('Non-finite landmark coordinate')


def fit_similarity(src, dst, reflection='auto'):
    """Least-squares rotation+uniform scale+translation, optionally with reflection.

    reflection: False (proper), True (reflected) or 'auto' (pick smaller residual).
    Uses the complex-number closed form (2-D Umeyama).
    """
    _check(src, dst, 'similarity')
    z = [complex(*p) for p in src]; w = [complex(*p) for p in dst]
    zc = sum(z) / len(z); wc = sum(w) / len(w)
    z0 = [v - zc for v in z]; w0 = [v - wc for v in w]
    norm = sum(abs(v) ** 2 for v in z0)
    if norm < 1e-12:
        raise ValueError('Landmarks are coincident; spread them across the board')
    candidates = []
    if reflection in (False, 'auto'):
        c = sum(a.conjugate() * b for a, b in zip(z0, w0)) / norm
        t = wc - c * zc
        candidates.append([[c.real, -c.imag, t.real], [c.imag, c.real, t.imag]])
    if reflection in (True, 'auto'):
        c = sum(a * b for a, b in zip(z0, w0)) / norm
        t = wc - c * zc.conjugate()
        # w = c * conj(z) + t
        candidates.append([[c.real, c.imag, t.real], [c.imag, -c.real, t.imag]])
    best = min(candidates, key=lambda m: sum(_err(m, s, d) ** 2 for s, d in zip(src, dst)))
    if scale_of(best) < 1e-9:
        raise ValueError('Degenerate registration')
    return best


def _solve3(a, b):
    """Gaussian elimination with partial pivoting for a 3x3 system."""
    m = [row[:] + [v] for row, v in zip(a, b)]
    for i in range(3):
        p = max(range(i, 3), key=lambda r: abs(m[r][i]))
        if abs(m[p][i]) < 1e-12:
            raise ValueError('Landmarks are collinear; add a landmark away from the line')
        m[i], m[p] = m[p], m[i]
        for r in range(3):
            if r != i:
                f = m[r][i] / m[i][i]
                m[r] = [x - f * y for x, y in zip(m[r], m[i])]
    return [m[i][3] / m[i][i] for i in range(3)]


def fit_affine(src, dst):
    _check(src, dst, 'affine')
    # Normalise for numerical conditioning.
    n = len(src)
    cx = sum(p[0] for p in src) / n; cy = sum(p[1] for p in src) / n
    s = math.sqrt(sum((p[0] - cx) ** 2 + (p[1] - cy) ** 2 for p in src) / n) or 1.0
    rows = [((p[0] - cx) / s, (p[1] - cy) / s, 1.0) for p in src]
    ata = [[sum(r[i] * r[j] for r in rows) for j in range(3)] for i in range(3)]
    sol = []
    for k in range(2):
        atb = [sum(r[i] * d[k] for r, d in zip(rows, dst)) for i in range(3)]
        sol.append(_solve3(ata, atb))
    norm = [[1 / s, 0, -cx / s], [0, 1 / s, -cy / s]]
    return compose([sol[0], sol[1]], norm)


def fit(src, dst, model='similarity'):
    return fit_similarity(src, dst) if model == 'similarity' else fit_affine(src, dst)


def _err(m, s, d):
    x, y = apply(m, s)
    return math.hypot(x - d[0], y - d[1])


def residuals(m, src, dst):
    return [_err(m, s, d) for s, d in zip(src, dst)]


def assess(src, dst, model='similarity'):
    """Fit and quantify alignment error.

    Returns the matrix, per-point residuals, RMS and max residual (fit error),
    and leave-one-out RMS (prediction error on points not used in the fit),
    which is the honest estimate of how well an unseen pad will be located.
    LOO is None when there are not enough points.
    """
    m = fit(src, dst, model)
    res = residuals(m, src, dst)
    rms = math.sqrt(sum(r * r for r in res) / len(res))
    loo = None
    if len(src) > MIN_POINTS[model]:
        errs = []
        for i in range(len(src)):
            s2 = src[:i] + src[i + 1:]; d2 = dst[:i] + dst[i + 1:]
            try:
                errs.append(_err(fit(s2, d2, model), src[i], dst[i]))
            except ValueError:
                errs = None
                break
        if errs:
            loo = math.sqrt(sum(e * e for e in errs) / len(errs))
    return {'matrix': m, 'residuals': res, 'rms': rms, 'max': max(res), 'loo_rms': loo,
            'mirrored': det(m) < 0, 'scale': scale_of(m), 'rotation_deg': rotation_deg(m)}


def rotation_deg(m):
    """Rotation in degrees. For a reflected transform: the rotation applied after a horizontal (X) mirror."""
    if det(m) < 0:
        return math.degrees(math.atan2(-m[1][0], -m[0][0]))
    return math.degrees(math.atan2(m[1][0], m[0][0]))


# --- view transforms (rotation in 90° steps + horizontal mirror) ----------

def view_matrix(rotation, mirror, w, h):
    """Map original image pixel coords to displayed (rotated/mirrored) coords.

    Returns (matrix, display_width, display_height). Mirror is applied first
    (horizontal flip), then counter-clockwise rotation, matching PIL's
    Image.transpose(FLIP_LEFT_RIGHT) followed by Image.rotate(rotation, expand=True).
    """
    if rotation not in (0, 90, 180, 270):
        raise ValueError('Rotation must be 0, 90, 180 or 270')
    m = [[-1.0, 0.0, float(w)], [0.0, 1.0, 0.0]] if mirror else [r[:] for r in IDENTITY]
    if rotation == 0:
        r, dw, dh = IDENTITY, w, h
    elif rotation == 90:   # CCW: (x, y) -> (y, w - x)
        r, dw, dh = [[0.0, 1.0, 0.0], [-1.0, 0.0, float(w)]], h, w
    elif rotation == 180:
        r, dw, dh = [[-1.0, 0.0, float(w)], [0.0, -1.0, float(h)]], w, h
    else:                  # 270 CCW: (x, y) -> (h - y, x)
        r, dw, dh = [[0.0, -1.0, float(h)], [1.0, 0.0, 0.0]], h, w
    return compose(r, m), dw, dh
