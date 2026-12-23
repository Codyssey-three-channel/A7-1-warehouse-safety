from pathlib import Path
import sys
import tempfile
import unittest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_splits import run_validation


class ParallelValidationTests(unittest.TestCase):
    def test_parallel_checks_match_serial_including_violation_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for split in ('train', 'val'):
                images, labels = root / split / 'images', root / split / 'labels'
                images.mkdir(parents=True); labels.mkdir()
                for i in range(3):
                    Image.new('RGB', (24, 16), (i*30, 20, 40)).save(images / f'{i}.png')
                    (labels / f'{i}.txt').write_text('9 0.5 0.5 0.2 0.2' if i == 1 else '0 0.5 0.5 0.2 0.2')
            one = run_validation(root, num_classes=1, workers=1)
            four = run_validation(root, num_classes=1, workers=4)
            self.assertEqual(one, four)
            self.assertFalse(one['passed'])
            checks = {v['check'] for v in one['violations']}
            self.assertIn('chk_label_integrity', checks)
            self.assertIn('chk_no_exact_duplicate_across_splits', checks)
            self.assertIn('chk_no_near_duplicate_across_splits', checks)


if __name__ == '__main__':
    unittest.main()
