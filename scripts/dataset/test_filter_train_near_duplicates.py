import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from filter_train_near_duplicates import derive_filtered_dataset


class FilteringTests(unittest.TestCase):
    def test_only_training_candidates_excluded_and_originals_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source'
            records = []
            for split, name in [('train', 'bad'), ('train', 'good'), ('val', 'reference')]:
                for kind, suffix in [('images', '.jpg'), ('labels', '.txt')]:
                    p = source / split / kind / (name + suffix)
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(b'unchanged')
                records.append(dict(split=split, sample_id=name))
            (source / 'manifest_records.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in records))
            report = dict(dataset_dir=str(source), violations=[dict(check='chk_no_near_duplicate_across_splits',
                detail='dHash dist=2: train/images/bad.jpg <-> val/images/reference.jpg')])
            target = Path(tmp) / 'filtered'
            derive_filtered_dataset(source, target, report, ['person'])
            self.assertTrue((source / 'train/images/bad.jpg').exists())
            self.assertFalse((target / 'train/images/bad.jpg').exists())
            self.assertFalse((target / 'train/labels/bad.txt').exists())
            self.assertEqual((target / 'val/images/reference.jpg').read_bytes(), b'unchanged')
            kept = [json.loads(x)['sample_id'] for x in (target / 'manifest_records.jsonl').read_text().splitlines()]
            self.assertEqual(kept, ['good', 'reference'])

    def test_other_failure_is_not_bypassed(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            report = dict(dataset_dir=str(source), violations=[dict(check='chk_label_integrity', detail='invalid label')])
            with self.assertRaises(ValueError):
                derive_filtered_dataset(source, source / 'out', report, ['person'])
            self.assertFalse((source / 'out').exists())


if __name__ == '__main__':
    unittest.main()
