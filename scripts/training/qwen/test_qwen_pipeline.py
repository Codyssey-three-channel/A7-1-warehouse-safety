"""질문 조회 파인튜닝 자료와 병합 도구 시험. GPU와 모델 없이 돈다."""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_llm_dataset as data  # noqa: E402
import export_qwen_gguf as export  # noqa: E402
import train_qwen_lora as train  # noqa: E402

from app.services.llm_query import FORBIDDEN_KEYWORDS  # noqa: E402

COUNTS = {"query": 180, "blank": 40, "unknown": 40, "glossary": 40, "reject": 40}
EVALS = [json.loads(line)["prompt"] for f in data.EVAL_FILES if f.exists() for line in f.read_text(encoding="utf-8").splitlines()]


class DatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rows, _ = data.build(7, COUNTS, EVALS)

    def test_same_seed_gives_same_rows(self) -> None:
        self.assertEqual(self.rows, data.build(7, COUNTS, EVALS)[0])

    def test_server_accepts_every_answer(self) -> None:
        self.assertEqual(data.server_check(self.rows), [])

    def test_prompt_is_what_the_app_sends(self) -> None:
        from app.core.config import get_settings
        from app.services.adapters import LocalLLMAdapter

        sent = []
        adapter = LocalLLMAdapter(http_post_json=lambda url, body: sent.append(json.loads(body)) or {"response": row["answer"]})
        adapter.settings = get_settings().model_copy(update={"llm_backend": "ollama"})
        row = next(r for r in self.rows if r["kind"] == "glossary")
        plan, _ = adapter.generate_query_plan(row["question"], row["terms"])
        self.assertEqual(sent[0]["prompt"], row["prompt"])
        self.assertEqual(plan["table"], "events")

    def test_evaluation_questions_do_not_leak(self) -> None:
        evals = [data._grams(p) for p in EVALS]
        self.assertTrue(data.too_close("어제 우선 확인 알림 전부 보여줘", evals))  # Q-001에 날짜만 붙인 것
        self.assertFalse([r["question"] for r in self.rows if data.too_close(r["question"], evals)])

    def test_unknown_word_is_copied_from_the_question(self) -> None:
        for row in self.rows:
            for word in json.loads(row["answer"])["unknown_terms"]:
                self.assertIn(word, row["question"])

    def test_train_and_val_do_not_share_meaning(self) -> None:
        tr, val = data.split(self.rows, 7)
        self.assertEqual(len(tr) + len(val), len(self.rows))
        self.assertFalse({r["group"] for r in tr} & {r["group"] for r in val})
        self.assertEqual({r["kind"] for r in val}, set(COUNTS))

    def test_reading_questions_have_no_blocked_word(self) -> None:
        for row in self.rows:
            if row["kind"] != "reject":
                self.assertFalse([k for k in FORBIDDEN_KEYWORDS if k in row["question"].lower()], row["question"])

    def test_bad_value_is_caught(self) -> None:
        plan = data._plan("events", {"alert_level": "PRIORITY"}, "알림")
        self.assertEqual(data.check_plan(plan), [])
        plan["filters"]["alert_level"] = "URGENT"
        self.assertTrue(data.check_plan(plan))


class TrainTests(unittest.TestCase):
    def test_decisive_part_skips_only_the_summary(self) -> None:
        class CharTokenizer:  # 글자 하나가 토큰 하나
            def apply_chat_template(self, messages, **_):
                return messages[0]["content"]

            def __call__(self, text, **_):
                return {"input_ids": [ord(c) for c in text], "offset_mapping": [(i, i + 1) for i in range(len(text))]}

        answer = json.dumps(data._plan("events", {}, "요약", 50, ("북창고",)), ensure_ascii=False)
        item = train.encode(CharTokenizer(), {"id": "x", "kind": "unknown", "prompt": "질문", "answer": answer}, 2048)
        kept = "".join(c for c, d in zip(answer + "<|im_end|>", item["decisive"]) if d)
        self.assertNotIn("요약", kept)
        self.assertIn("북창고", kept)
        self.assertIn('"limit": 50', kept)
        with self.assertRaises(SystemExit):
            train.encode(CharTokenizer(), {"id": "x", "kind": "unknown", "prompt": "질문" * 100, "answer": answer}, 100)

    def test_learning_rate_rises_then_falls(self) -> None:
        rates = [train.lr_at(s, 100, 1.0) for s in range(100)]
        self.assertEqual(max(rates), 1.0)
        self.assertLess(rates[0], 0.3)
        self.assertLess(rates[-1], 0.01)

    def test_modelfile_matches_the_training_text(self) -> None:
        text = export.MODELFILE.format(gguf="m.gguf")
        self.assertIn('"""<|im_start|>user\n{{ .Prompt }}<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"""', text)


@unittest.skipUnless(importlib.util.find_spec("safetensors") and importlib.util.find_spec("torch"), "torch와 safetensors가 없다")
class MergeTests(unittest.TestCase):
    def test_merge_adds_lora_and_stops_on_unknown_layer(self) -> None:
        import torch
        from safetensors.torch import load_file, save_file

        with tempfile.TemporaryDirectory() as tmp:
            base, lora, out = Path(tmp, "b"), Path(tmp, "l"), Path(tmp, "o")
            base.mkdir(), lora.mkdir()
            layer = "model.language_model.layers.0.mlp.up_proj.weight"
            save_file({layer: torch.zeros(3, 2, dtype=torch.bfloat16), "other": torch.ones(1)}, base / "model.safetensors")
            (base / "config.json").write_text("{}")
            (lora / "adapter_config.json").write_text(json.dumps({"r": 1, "lora_alpha": 2}))
            name = "base_model.model.model.layers.{}.mlp.up_proj.lora_{}.weight"
            pair = {name.format(0, "A"): torch.ones(1, 2), name.format(0, "B"): torch.ones(3, 1)}
            save_file(pair, lora / "adapter_model.safetensors")
            self.assertEqual(export.merge(base, lora, out), 1)
            merged = load_file(out / "model.safetensors")
            self.assertTrue(torch.equal(merged[layer], torch.full((3, 2), 2.0, dtype=torch.bfloat16)))
            self.assertTrue((out / "config.json").exists())
            save_file(pair | {name.format(9, "A"): torch.ones(1, 2), name.format(9, "B"): torch.ones(3, 1)}, lora / "adapter_model.safetensors")
            with self.assertRaises(SystemExit):
                export.merge(base, lora, out)


if __name__ == "__main__":
    unittest.main()
