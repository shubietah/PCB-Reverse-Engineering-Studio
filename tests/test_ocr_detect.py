import unittest
from PIL import Image, ImageDraw, ImageFont
from pcb_studio import ocr

try:
    import numpy as np, cv2
    HAVE_CV = True
except ImportError:
    HAVE_CV = False


@unittest.skipUnless(ocr.find_tesseract(), 'Tesseract not installed (optional)')
class OcrTests(unittest.TestCase):
    def marking(self, text='L33 2B7'):
        im = Image.new('RGB', (160, 60), (30, 30, 30)); d = ImageDraw.Draw(im)
        d.text((12, 12), text, font=ImageFont.load_default(size=28), fill=(200, 200, 200))
        return im

    def test_reads_light_on_dark_and_rotated(self):
        for im in (self.marking(), self.marking().rotate(90, expand=True)):
            res = ocr.read_marking(im)
            self.assertEqual(res[0]['text'], 'L33 2B7')
            self.assertGreater(res[0]['confidence'], 70)

    def test_blank_crop_gives_no_candidates(self):
        self.assertEqual(ocr.read_marking(Image.new('RGB', (80, 40), (20, 90, 40)), rotations=(0,)), [])


@unittest.skipUnless(HAVE_CV, 'OpenCV not installed (optional)')
class DetectionTests(unittest.TestCase):
    def test_held_out_synthetic_precision_recall(self):
        from pcb_studio import detect
        r = detect.evaluate(range(1000, 1015))  # held-out seeds (tuning used 0-19)
        self.assertGreaterEqual(r['precision'], 0.70, r)
        self.assertGreaterEqual(r['recall'], 0.75, r)

    def test_empty_board_has_no_proposals(self):
        from pcb_studio import detect
        self.assertEqual(detect.propose_components(np.full((400, 600, 3), (22, 96, 52), np.uint8)), [])

    def test_iou_and_matching(self):
        from pcb_studio import detect
        self.assertAlmostEqual(detect.iou([0, 0, 10, 10], [5, 0, 15, 10]), 1 / 3)
        self.assertEqual(detect.match([{'box': [0, 0, 10, 10], 'score': 1}], [[0, 0, 10, 10], [50, 50, 60, 60]]), (1, 0, 1))


if __name__ == '__main__':
    unittest.main()
