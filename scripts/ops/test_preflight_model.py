"""배포 전 점검이 빠지거나 바뀐 모델 파일을 잡는지 확인한다."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import preflight_check


class ModelFileTests(unittest.TestCase):
    def test_missing_and_changed_model_files_are_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            cards = Path(tmp) / "cards.json"
            cards.write_text(json.dumps([{"file": "a.pt", "sha256": "2c26b46b68ffc68ff99b453c1d30413413422d706483bfa0f98a5e886266e7ae"}]))
            env = {"DETECTOR_BACKEND": "yolo26", "DETECTOR_WEIGHTS_PATH": "/models/a.pt", "MODELS_DIR": tmp}

            def model_errors():
                with mock.patch.object(preflight_check, "MODEL_CARDS", cards):
                    return [e for e in preflight_check.check_prod_env(env) if "모델 파일" in e]

            self.assertIn("없습니다", model_errors()[0])
            (Path(tmp) / "a.pt").write_bytes(b"foo")
            self.assertEqual(model_errors(), [])
            (Path(tmp) / "a.pt").write_bytes(b"bar")
            self.assertIn("SHA-256", model_errors()[0])

    def test_segmenter_file_is_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"SEGMENTER_BACKEND": "mobilesam", "SEGMENTER_WEIGHTS_PATH": "/models/m.pt", "MODELS_DIR": tmp}

            def errors():
                return [e for e in preflight_check.check_prod_env(env) if "윤곽" in e]

            self.assertIn("없습니다", errors()[0])
            (Path(tmp) / "m.pt").write_bytes(b"foo")
            self.assertIn("SHA-256", errors()[0])
            with mock.patch.object(preflight_check, "SEGMENTER_SHA256", "2c26b46b68ffc68ff99b453c1d30413413422d706483bfa0f98a5e886266e7ae"):
                self.assertEqual(errors(), [])

    def test_face_model_is_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"MODELS_DIR": tmp}

            def errors():
                return [e for e in preflight_check.check_prod_env(env) if "얼굴" in e]

            self.assertIn("비어", errors()[0])
            env["FACE_MODEL_PATH"] = "/models/f.onnx"
            self.assertIn("없습니다", errors()[0])
            (Path(tmp) / "f.onnx").write_bytes(b"foo")
            self.assertIn("SHA-256", errors()[0])
            with mock.patch.object(preflight_check, "FACE_SHA256", "2c26b46b68ffc68ff99b453c1d30413413422d706483bfa0f98a5e886266e7ae"):
                self.assertEqual(errors(), [])


if __name__ == "__main__":
    unittest.main()
