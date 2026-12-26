"""가린 사진을 만드는 계산과 세기."""

import random
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_covered_lens import cover, haze, measure  # noqa: E402


class EvalCoveredLens(unittest.TestCase):
    def setUp(self):
        cells = np.random.default_rng(0).integers(30, 226, (45, 80, 3)).astype("uint8")
        self.photo = Image.fromarray(cells).resize((1280, 720), Image.NEAREST)

    def test_covered_part_grows_with_the_share(self):
        flat = [np.asarray(cover(self.photo, s, random.Random(1)).convert("L"), dtype=float).std() for s in (0.5, 0.95)]
        self.assertLess(flat[1], flat[0])

    def test_counts_clear_and_covered_photos(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.jpg"
            self.photo.save(path)
            result = measure([path], 1, 0)
        self.assertEqual(result["멀쩡한 사진"], (0, 1))
        self.assertEqual(result["95% 가림"], (1, 1))
        self.assertEqual(haze(self.photo, random.Random(0)).size, (640, 360))


if __name__ == "__main__":
    unittest.main()
