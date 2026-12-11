import unittest
try:
    import cv2, numpy as np
    HAVE_CV = True
except ImportError:
    HAVE_CV = False


@unittest.skipUnless(HAVE_CV, 'OpenCV not installed (optional)')
class StitchTests(unittest.TestCase):
    def texture(self, seed, w=900, h=600):
        rng = np.random.default_rng(seed)
        a = rng.integers(0, 255, (h // 6, w // 6, 3), dtype=np.uint8)
        a = cv2.resize(a, (w, h), interpolation=cv2.INTER_CUBIC)
        for _ in range(250):
            x, y = int(rng.integers(0, w)), int(rng.integers(0, h)); cv2.circle(a, (x, y), int(rng.integers(3, 14)), tuple(int(v) for v in rng.integers(0, 255, 3)), -1)
        return a

    def test_overlapping_shift_is_recovered(self):
        from pcb_studio import vision
        full = self.texture(1)
        A, B = full[:, :560].copy(), full[:, 340:].copy()
        mosaic, st = vision.stitch_pair(A, B)
        self.assertLess(st['rms_px'], 1.5)
        self.assertLessEqual(abs(st['size'][0] - 900), 3); self.assertLessEqual(abs(st['size'][1] - 600), 3)
        ox, oy = st['offset']
        right = mosaic[oy + 50:oy + 550, ox + 600:ox + 850].astype(int)
        self.assertLess(np.abs(right - full[50:550, 600:850].astype(int)).mean(), 12)

    def test_unrelated_photos_rejected(self):
        from pcb_studio import vision
        with self.assertRaises(ValueError):
            vision.stitch_pair(self.texture(1, 500, 400), self.texture(2, 500, 400))


if __name__ == '__main__':
    unittest.main()
