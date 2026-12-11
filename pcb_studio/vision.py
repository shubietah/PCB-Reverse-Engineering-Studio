"""Optional OpenCV helpers. Results are visual aids only, never electrical evidence."""
import math


def _cv():
    try:
        import cv2, numpy as np
    except ImportError as e:  # pragma: no cover - depends on optional install
        raise RuntimeError('Install the optional vision dependencies (requirements-vision.txt)') from e
    return cv2, np


def stitch_pair(img_a, img_b, min_inliers=40, max_rms=3.0, max_features=6000):
    """Stitch two overlapping photographs of the SAME board side taken square-on.

    img_a, img_b: RGB numpy arrays. Returns (mosaic, stats). The mosaic keeps
    image A's pixel frame (offset by stats['offset']). Refuses when the
    planar homography is not supported by enough RANSAC inliers or the inlier
    reprojection error is high: tall components cause parallax and a PCB
    photographed at an angle is not a single plane.
    """
    cv2, np = _cv()
    ga = cv2.cvtColor(img_a, cv2.COLOR_RGB2GRAY); gb = cv2.cvtColor(img_b, cv2.COLOR_RGB2GRAY)
    orb = cv2.ORB_create(max_features)
    ka, da = orb.detectAndCompute(ga, None); kb, db = orb.detectAndCompute(gb, None)
    if da is None or db is None or len(ka) < min_inliers or len(kb) < min_inliers:
        raise ValueError('Not enough distinctive features; increase overlap or image detail')
    matches = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(db, da, k=2)
    good = [m for m, n in (x for x in matches if len(x) == 2) if m.distance < 0.75 * n.distance]
    if len(good) < min_inliers:
        raise ValueError(f'Only {len(good)} reliable feature matches; at least {min_inliers} required')
    src = np.float32([kb[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    dst = np.float32([ka[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    H, mask = cv2.findHomography(src, dst, cv2.RANSAC, 2.0)
    if H is None:
        raise ValueError('No consistent transform found between the photos')
    inl = mask.ravel().astype(bool)
    proj = cv2.perspectiveTransform(src[inl], H)
    rms = float(np.sqrt(np.mean(np.sum((proj - dst[inl]) ** 2, axis=2))))
    stats = {'matches': len(good), 'inliers': int(inl.sum()), 'rms_px': rms, 'homography': H.tolist()}
    if stats['inliers'] < min_inliers or rms > max_rms:
        raise ValueError(f'Stitch rejected: {stats["inliers"]} inliers, {rms:.2f} px RMS (limits {min_inliers}, {max_rms} px)')
    ha, wa = ga.shape; hb, wb = gb.shape
    corners = cv2.perspectiveTransform(np.float32([[0, 0], [wb, 0], [wb, hb], [0, hb]]).reshape(-1, 1, 2), H).reshape(-1, 2)
    allx = np.concatenate([corners[:, 0], [0, wa]]); ally = np.concatenate([corners[:, 1], [0, ha]])
    x0, y0 = int(math.floor(allx.min())), int(math.floor(ally.min()))
    x1, y1 = int(math.ceil(allx.max())), int(math.ceil(ally.max()))
    if (x1 - x0) * (y1 - y0) > 120_000_000:
        raise ValueError('Mosaic would exceed 120 megapixels')
    T = np.array([[1, 0, -x0], [0, 1, -y0], [0, 0, 1]], dtype=np.float64)
    mosaic = cv2.warpPerspective(img_b, T @ H, (x1 - x0, y1 - y0))
    mosaic[-y0:-y0 + ha, -x0:-x0 + wa] = img_a
    stats['offset'] = [-x0, -y0]
    stats['size'] = [x1 - x0, y1 - y0]
    return mosaic, stats
