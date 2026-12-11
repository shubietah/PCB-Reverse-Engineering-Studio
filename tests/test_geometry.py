import math, random, unittest
from PIL import Image
from pcb_studio import geometry as g


def make(theta, s, tx, ty, mirror=False):
    c, si = math.cos(math.radians(theta)) * s, math.sin(math.radians(theta)) * s
    m = [[c, -si, tx], [si, c, ty]]
    return g.compose(m, [[-1, 0, 0], [0, 1, 0]]) if mirror else m


class GeometryTests(unittest.TestCase):
    def setUp(self):
        rnd = random.Random(7)
        self.src = [(rnd.uniform(0, 2000), rnd.uniform(0, 1500)) for _ in range(8)]

    def close(self, a, b, tol=1e-6):
        for ra, rb in zip(a, b):
            for x, y in zip(ra, rb):
                self.assertAlmostEqual(x, y, delta=tol)

    def test_similarity_recovery_proper_and_mirrored(self):
        for mirror in (False, True):
            m = make(23.0, 0.87, 140.0, -55.0, mirror)
            dst = [g.apply(m, p) for p in self.src]
            a = g.assess(self.src, dst, 'similarity')
            self.close(a['matrix'], m)
            self.assertEqual(a['mirrored'], mirror)
            self.assertLess(a['rms'], 1e-6); self.assertLess(a['loo_rms'], 1e-6)
            self.assertAlmostEqual(a['scale'], 0.87, places=9)
            self.assertAlmostEqual(a['rotation_deg'], 23.0, places=6)

    def test_affine_recovery(self):
        m = [[1.1, 0.05, 10.0], [-0.03, 0.95, 4.0]]
        dst = [g.apply(m, p) for p in self.src]
        self.close(g.fit_affine(self.src, dst), m)

    def test_noise_is_reported_not_hidden(self):
        rnd = random.Random(3); m = make(-4, 1.1, 5, 9, True)
        dst = [(x + rnd.gauss(0, 1.0), y + rnd.gauss(0, 1.0)) for x, y in (g.apply(m, p) for p in self.src)]
        a = g.assess(self.src, dst)
        self.assertGreater(a['rms'], 0.3); self.assertLess(a['rms'], 2.0)
        self.assertGreater(a['loo_rms'], a['rms'])  # prediction error exceeds fit error

    def test_degenerate_inputs(self):
        self.assertRaises(ValueError, g.fit_similarity, [(0, 0)], [(1, 1)])
        self.assertRaises(ValueError, g.fit_similarity, [(5, 5), (5, 5)], [(1, 1), (2, 2)])
        self.assertRaises(ValueError, g.fit_affine, [(0, 0), (1, 1), (2, 2)], [(0, 0), (1, 1), (2, 2)])
        self.assertRaises(ValueError, g.fit_affine, [(0, 0), (1, 0)], [(0, 0), (1, 0)])
        self.assertRaises(ValueError, g.fit_similarity, [(0, 0), (float('nan'), 1)], [(0, 0), (1, 1)])
        self.assertIsNone(g.assess([(0, 0), (10, 0)], [(1, 1), (11, 1)])['loo_rms'])

    def test_invert_compose(self):
        m = make(37, 2.5, -3, 8, True)
        self.close(g.compose(g.invert(m), m), g.IDENTITY)

    def test_view_matrix_matches_pil_transpose(self):
        w, h = 7, 4; px = (5, 1)
        im = Image.new('L', (w, h), 0); im.putpixel(px, 255)
        ops = {90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_270}
        for rot in (0, 90, 180, 270):
            for mirror in (False, True):
                t = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if mirror else im
                if rot: t = t.transpose(ops[rot])
                found = next((x, y) for y in range(t.height) for x in range(t.width) if t.getpixel((x, y)) == 255)
                m, dw, dh = g.view_matrix(rot, mirror, w, h)
                self.assertEqual((dw, dh), t.size)
                cx, cy = g.apply(m, (px[0] + .5, px[1] + .5))
                self.assertEqual((math.floor(cx), math.floor(cy)), found, (rot, mirror))


if __name__ == '__main__':
    unittest.main()
