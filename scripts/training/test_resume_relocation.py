"""Verify a replay cannot inherit the original data/output paths from its checkpoint."""
from pathlib import Path
import sys
import tempfile
import types
import importlib.util
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_yolo import build_resume_kwargs


@unittest.skipUnless(importlib.util.find_spec("ultralytics"), "학습 PC에서만 실행")
class ResumeRelocationTests(unittest.TestCase):
    def test_pinned_trainer_preserves_optimizer_resume_and_overrides_paths(self):
        from ultralytics.cfg import get_cfg
        from ultralytics.engine.trainer import BaseTrainer
        from ultralytics.cfg import get_save_dir
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            checkpoint=root/'last.pt';checkpoint.write_bytes(b'not loaded')
            new_data=root/'new_data.yaml'
            new_output=root/'new_run/yolov8n'
            options=build_resume_kwargs(new_data,new_output)
            old=get_cfg(overrides=dict(model=str(checkpoint),data='D:/old/data.yaml',
                project='D:/old/run',name='yolov8n',save_dir='D:/old/run/yolov8n',epochs=100))
            trainer=BaseTrainer.__new__(BaseTrainer)
            trainer.args=get_cfg(overrides={**options,'resume':str(checkpoint)})
            with patch('ultralytics.engine.trainer.check_file',return_value=str(checkpoint)), \
                 patch('ultralytics.engine.trainer.load_checkpoint',return_value=(types.SimpleNamespace(args=vars(old)),None)):
                trainer.check_resume({**options,'model':str(checkpoint),'resume':str(checkpoint)})
            self.assertTrue(trainer.resume)
            self.assertEqual(trainer.args.data,str(new_data))
            self.assertEqual(Path(get_save_dir(trainer.args)),new_output)
            self.assertEqual(trainer.args.epochs,100)
            self.assertEqual(trainer.args.workers,0)
            self.assertEqual(trainer.args.batch,2)


if __name__=='__main__':
    unittest.main()
