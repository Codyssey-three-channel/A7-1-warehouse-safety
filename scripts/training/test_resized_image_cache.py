import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))


@unittest.skipUnless(importlib.util.find_spec('ultralytics') is not None, 'Optional training runtime required')
class PixelCacheTests(unittest.TestCase):
    def setUp(self):
        import cv2
        import numpy as np
        from ultralytics.data.base import BaseDataset
        import resized_image_cache as cache
        self.original = cache._ORIGINAL_LOAD or BaseDataset.load_image
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.data = self.root / 'data'
        self.cache = self.root / 'cache'
        images = self.data / 'train/images'
        images.mkdir(parents=True)
        (self.data / 'train/labels').mkdir()
        rng = np.random.default_rng(42)
        records = []
        for i, shape in enumerate(((90, 160, 3), (120, 65, 3))):
            image = rng.integers(0, 256, shape, dtype=np.uint8)
            path = images / f'{i}.png'
            path.write_bytes(cv2.imencode('.png', image)[1].tobytes())
            records.append(dict(split='train', sample_id=str(i), sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
            (self.data / 'train/labels' / f'{i}.txt').write_text('0 0.5 0.5 0.2 0.2\n')
        (self.data / 'manifest_records.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in records))
        with patch('resource_guard.snapshot', return_value=dict(available_ram_gb=16, available_commit_gb=32)), \
             patch('resized_image_cache.shutil.disk_usage', return_value=types.SimpleNamespace(free=100 * 1024**3)):
            cache.build_cache(self.data, self.cache, imgsz=64)

    def tearDown(self):
        from ultralytics.data.base import BaseDataset
        BaseDataset.load_image = self.original
        self.temporary.cleanup()

    def dummy(self, augment):
        import cv2
        from ultralytics.data.base import BaseDataset
        paths = sorted((self.data / 'train/images').glob('*.png'))
        obj = types.SimpleNamespace(im_files=[str(p) for p in paths], npy_files=[p.with_suffix('.npy') for p in paths],
            tile=False, channels=3, imgsz=64, cache=False, ims=[None]*2, im_hw0=[None]*2, im_hw=[None]*2,
            augment=augment, buffer=[], max_buffer_length=2, cv2_flag=cv2.IMREAD_COLOR)
        obj._load_source = types.MethodType(BaseDataset._load_source, obj)
        return obj

    def test_pixels_original_geometry_and_buffer_eviction_match(self):
        import numpy as np
        from ultralytics.data.base import BaseDataset
        from resized_image_cache import install_cache
        install_cache(self.data, self.cache, 64)
        for augment in (False, True):
            left, right = self.dummy(augment), self.dummy(augment)
            for index in (0, 1, 0, 1):
                baseline = self.original(left, index)
                optimized = BaseDataset.load_image(right, index)
                np.testing.assert_array_equal(baseline[0], optimized[0])
                self.assertEqual(baseline[1:], optimized[1:])
                self.assertEqual(left.buffer, right.buffer)

    def test_stale_source_and_other_resize_modes_fall_back(self):
        import cv2
        import numpy as np
        from ultralytics.data.base import BaseDataset
        from resized_image_cache import install_cache
        install_cache(self.data, self.cache, 64)
        for options in (dict(rect_mode=False), dict(resize_short=True)):
            a = self.original(self.dummy(False), 0, **options)
            b = BaseDataset.load_image(self.dummy(False), 0, **options)
            np.testing.assert_array_equal(a[0], b[0])
            self.assertEqual(a[1:], b[1:])
        source = self.data / 'train/images/0.png'
        source.write_bytes(cv2.imencode('.png', np.zeros((90, 160, 3), dtype=np.uint8))[1].tobytes())
        a = self.original(self.dummy(False), 0)
        b = BaseDataset.load_image(self.dummy(False), 0)
        np.testing.assert_array_equal(a[0], b[0])

    def test_augmented_training_tensors_and_boxes_match(self):
        import random
        import numpy as np
        import torch
        from ultralytics.cfg import get_cfg
        from ultralytics.data.dataset import YOLODataset
        from ultralytics.data.base import BaseDataset
        from resized_image_cache import install_cache
        def dataset():
            return YOLODataset(img_path=str(self.data / 'train/images'), imgsz=64, batch_size=2,
                augment=True, hyp=get_cfg(), cache=False, rect=False,
                data={'names': {0: 'person'}, 'nc': 1, 'channels': 3}, task='detect')
        BaseDataset.load_image = self.original
        baseline = dataset()
        random.seed(7); np.random.seed(7); torch.manual_seed(7)
        expected = [baseline[i] for i in range(2)]
        install_cache(self.data, self.cache, 64)
        optimized = dataset()
        random.seed(7); np.random.seed(7); torch.manual_seed(7)
        actual = [optimized[i] for i in range(2)]
        for left, right in zip(expected, actual):
            for field in ('img', 'cls', 'bboxes'):
                self.assertTrue(torch.equal(left[field], right[field]), field)


if __name__ == '__main__':
    unittest.main()
