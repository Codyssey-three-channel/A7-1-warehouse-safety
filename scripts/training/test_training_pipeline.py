"""scripts/training 단위 테스트 (GPU/ultralytics 없이 Q7 가드·Replay Buffer·승격 게이트·해시 검증)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "training"))

import build_retrain_pool  # noqa: E402
import eval_on_q40  # noqa: E402
import export_onnx  # noqa: E402
import train_yolo  # noqa: E402


class TrainingPipelineTests(unittest.TestCase):
    def test_train_plan_preserves_color_and_flip_guards(self) -> None:
        plan = train_yolo.build_train_plan(ROOT / "configs" / "train" / "baseline_6class.yaml")
        self.assertEqual(plan["imgsz"], 640)
        self.assertEqual(plan["flipud"], 0.0)
        self.assertLessEqual(plan["hsv_h"], 0.02)

    def test_retrain_pool_blocks_test_split_and_caps_synthetic(self) -> None:
        prior = [{"id": f"r{i}", "split": "train", "is_synthetic": False} for i in range(20)]
        prior += [{"id": f"s{i}", "split": "train", "is_synthetic": True} for i in range(20)]
        fp = [{"id": f"fp{i}", "split": "train", "is_synthetic": False} for i in range(4)]

        built = build_retrain_pool.build_retrain_manifest(
            prior_train_records=prior,
            new_fp_records=fp,
            replay_ratio=0.25,
            max_synthetic_ratio=0.30,
            seed=7,
        )
        self.assertEqual(built["new_fp_count"], 4)
        self.assertEqual(built["replay_real_count"], 5)
        self.assertLessEqual(built["synthetic_ratio"], 0.30)

        with self.assertRaises(ValueError):
            build_retrain_pool.build_retrain_manifest(
                prior_train_records=[{"id": "t1", "split": "test", "is_synthetic": False}],
                new_fp_records=[],
            )

    def test_promotion_gate_enforces_safety_recall_and_no_auto_deploy(self) -> None:
        base = {"map50_95": 0.62, "per_class_recall": {"person": 0.90, "fire_extinguisher": 0.85}}
        ok_cand = {"map50_95": 0.65, "per_class_recall": {"person": 0.90, "fire_extinguisher": 0.845}}
        r_ok = eval_on_q40.evaluate_promotion_gate(baseline_metrics=base, candidate_metrics=ok_cand)
        self.assertTrue(r_ok["passed"])
        self.assertTrue(r_ok["requires_f15_approval"])
        self.assertFalse(r_ok["auto_deploy_allowed"])

        bad_cand = {"map50_95": 0.66, "per_class_recall": {"person": 0.91, "fire_extinguisher": 0.78}}
        r_bad = eval_on_q40.evaluate_promotion_gate(baseline_metrics=base, candidate_metrics=bad_cand)
        self.assertFalse(r_bad["passed"])
        self.assertTrue(any("fire_extinguisher" in msg for msg in r_bad["reasons"]))

        syn_cand = {"map50_95": 0.70, "per_class_recall": {"person": 0.95, "fire_extinguisher": 0.95}, "synthetic_in_test_count": 2}
        r_syn = eval_on_q40.evaluate_promotion_gate(baseline_metrics=base, candidate_metrics=syn_cand)
        self.assertFalse(r_syn["passed"])

    def test_export_manifest_sha256(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pt = Path(td) / "best.pt"
            ox = Path(td) / "best.onnx"
            pt.write_bytes(b"pt-bytes")
            ox.write_bytes(b"onnx-bytes")
            m = export_onnx.build_export_manifest(pt, ox, imgsz=640, opset=17)
            self.assertEqual(len(m["source_sha256"]), 64)
            self.assertEqual(len(m["onnx_sha256"]), 64)
            self.assertTrue(m["requires_f15_approval"])
            self.assertTrue(json.dumps(m))


if __name__ == "__main__":
    unittest.main()
