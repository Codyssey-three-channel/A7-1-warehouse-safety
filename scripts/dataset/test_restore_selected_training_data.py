import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from restore_selected_training_data import restore


class RestoreTests(unittest.TestCase):
    def fixture(self,root):
        source=root/'source';selection=root/'selection'
        selection.mkdir()
        records=[];integrity=[]
        for split in ('train','val'):
            (source/split/'images').mkdir(parents=True)
            (selection/split/'labels').mkdir(parents=True)
            image=source/split/'images'/(split+'.jpg')
            image.write_bytes((split+' image').encode())
            label=selection/split/'labels'/(split+'.txt')
            label.write_text('0 0.5 0.5 0.2 0.3\n')
            image_hash=hashlib.sha256(image.read_bytes()).hexdigest()
            records.append(dict(sample_id=split,split=split,source_path=split+'.jpg',sha256=image_hash))
            integrity.append(dict(sample_id=split,split=split,image_sha256=image_hash,
                label_sha256=hashlib.sha256(label.read_bytes()).hexdigest()))
        manifest=selection/'manifest_records.jsonl'
        manifest.write_text(''.join(json.dumps(r)+'\n' for r in records))
        (selection/'integrity.json').write_text(json.dumps(dict(manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),records=integrity)))
        (selection/'filter_audit.json').write_text('{}')
        return source,selection

    def test_restore_preserves_manifest_labels_and_images_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source,selection=self.fixture(root)
            target=root/'restored'
            result=restore(source,selection,target)
            self.assertTrue(result.exists())
            self.assertEqual((target/'manifest_records.jsonl').read_bytes(),(selection/'manifest_records.jsonl').read_bytes())
            self.assertEqual((target/'val/images/val.jpg').read_bytes(),(source/'val/images/val.jpg').read_bytes())
            self.assertEqual((target/'train/labels/train.txt').read_bytes(),(selection/'train/labels/train.txt').read_bytes())
            self.assertEqual(json.loads((target/'RESTORE_STATUS.json').read_text())['state'],'completed')
            with self.assertRaises(FileExistsError):
                restore(source,selection,target)

    def test_changed_source_is_rejected_and_never_marked_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source,selection=self.fixture(root)
            (source/'train/images/train.jpg').write_bytes(b'changed')
            target=root/'restored'
            with self.assertRaisesRegex(ValueError,'Source image changed'):
                restore(source,selection,target)
            self.assertEqual(json.loads((target/'RESTORE_STATUS.json').read_text())['state'],'failed')


if __name__=='__main__':
    unittest.main()
