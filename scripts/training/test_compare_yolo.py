"""Ensure automated comparison cannot train empty or invalid datasets."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class ComparisonGuards(unittest.TestCase):
    def test_continue_requires_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / 'dataset.yaml'
            data.write_text('names: [person]')
            proc = subprocess.run([sys.executable, str(Path(__file__).with_name('compare_yolo.py')),
                                   '--data', str(data), '--output', str(root / 'missing'), '--continue-run'],
                                  capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('existing output directory', proc.stderr)
            self.assertFalse((root / 'missing').exists())

    def test_empty_dataset_blocks_before_model_loading(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / 'dataset.yaml'
            data.write_text('names: [person, cardboard_box, wood_crate, fire_extinguisher, jerrycan, hand_cart]', encoding='utf-8')
            proc = subprocess.run([sys.executable, str(Path(__file__).with_name('compare_yolo.py')),
                                   '--data', str(data), '--output', str(root / 'output')],
                                  capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('empty train/val', proc.stderr)
            self.assertTrue((root / 'output/validation.json').exists())
            self.assertFalse((root / 'output/comparison.json').exists())

    def test_bad_label_blocks_before_model_loading(self):
        with tempfile.TemporaryDirectory() as tmp:
            from PIL import Image
            root = Path(tmp)
            for split, color in [('train', 'red'), ('val', 'blue')]:
                (root / split / 'images').mkdir(parents=True)
                (root / split / 'labels').mkdir()
                Image.new('RGB', (10, 10), color).save(root / split / 'images/one.png')
                (root / split / 'labels/one.txt').write_text('99 0.5 0.5 0.2 0.2')
            data = root / 'dataset.yaml'
            data.write_text('names: [person, cardboard_box, wood_crate, fire_extinguisher, jerrycan, hand_cart]')
            proc = subprocess.run([sys.executable, str(Path(__file__).with_name('compare_yolo.py')),
                                   '--data', str(data), '--output', str(root / 'output')],
                                  capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0)
            result = json.loads((root / 'output/validation.json').read_text())
            self.assertFalse(result['passed'])
            self.assertFalse((root / 'output/comparison.json').exists())


if __name__ == '__main__':
    unittest.main()
