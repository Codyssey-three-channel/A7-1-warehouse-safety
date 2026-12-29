"""질문 조회 파인튜닝 자료와 병합 도구 시험. GPU와 모델 없이 돈다."""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_llm_dataset as data  # noqa: E402
import evaluate_qwen  # noqa: E402
import export_qwen_gguf as export  # noqa: E402
import gpt_questions  # noqa: E402
import human_questions  # noqa: E402
import question_topics  # noqa: E402
import run_qwen  # noqa: E402
import train_qwen_lora as train  # noqa: E402

from app.services.glossary import split_other_objects  # noqa: E402
from app.services.llm_query import FORBIDDEN_KEYWORDS  # noqa: E402

COUNTS = {"query": 180, "blank": 40, "unknown": 40, "glossary": 40, "reject": 40, "zone": 40, "several": 60, "count": 40, "casual": 80, "boundary": 60}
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
        self.assertIn(json.dumps({t: s for t, _, s in row["terms"]}, ensure_ascii=False), sent[0]["prompt"])
        self.assertEqual(plan["table"], "events")

    def test_term_scores_look_like_the_search_and_do_not_give_the_answer(self) -> None:
        related, unrelated, beaten = [], [], 0
        for row in self.rows:
            said, terms = data.norm(row["question"]), row["terms"]
            self.assertTrue(all(len(t) == 3 for t in terms), row["id"])
            self.assertEqual(terms, sorted(terms, key=lambda t: (data.norm(t[0]) not in said, -t[2])), row["id"])
            hit = [s for t, _, s in terms if data.norm(t) in said]
            miss = [s for t, _, s in terms if data.norm(t) not in said]
            related += hit
            unrelated += miss
            if row["kind"] == "glossary":
                self.assertEqual(len(hit), 1, row["question"])
                beaten += any(s > hit[0] for s in miss)
        for scores, (low, high) in ((related, data.RELATED_SCORE), (unrelated, data.UNRELATED_SCORE)):
            self.assertTrue(scores and all(low <= s <= high for s in scores))
        self.assertGreater(max(unrelated), min(related))  # 분포가 겹친다
        self.assertTrue(beaten)  # 상관없는 용어의 점수가 더 높은 예도 있다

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

    def test_new_kinds_follow_the_rules(self) -> None:
        by_kind = {k: [(r["question"], json.loads(r["answer"])) for r in self.rows if r["kind"] == k] for k in data.NEW_COUNTS}
        for question, plan in by_kind["zone"]:
            if isinstance(plan["filters"]["zone_id"], str):  # 하나를 물으면 켜졌는지로 거르지 않는다
                self.assertEqual({v for k, v in plan["filters"].items() if k != "zone_id"}, {None}, question)
        for question, plan in by_kind["several"]:
            self.assertEqual(sum(isinstance(v, list) for v in plan["filters"].values()), 1, question)
        for question, plan in by_kind["count"]:
            asks_photos = "점검" in question or "카메라" in question or plan["filters"].get("inspection_verdict") == "NORMAL"
            self.assertEqual(plan["table"], "inspections" if asks_photos else "events", question)

    def test_topics_are_added_after_the_same_first_rows(self) -> None:
        extra = {kind: 40 for kind in question_topics.MAKERS}
        rows, _ = data.build(7, COUNTS | extra, EVALS)
        self.assertEqual(rows[: len(self.rows)], self.rows)  # 앞의 자료는 글자까지 그대로다
        self.assertFalse(set(question_topics.MAKERS) & set(data.COUNTS | data.NEW_COUNTS | data.V7_COUNTS))
        new = rows[len(self.rows) :]
        self.assertEqual(data.server_check(new), [])
        for row in new:
            plan = json.loads(row["answer"])
            asked, words = {k: v for k, v in plan["filters"].items() if v is not None}, "".join(row["question"].split())
            self.assertEqual("구역" in asked.get("zone_id", ""), any(f"구역{n}" in words for n in range(1, 13)), row["question"])
            if row["kind"] == "zone_news":
                self.assertEqual(set(asked), {"zone_id"}, row["question"])
            if row["kind"] == "similar_object":  # 되묻거나 물건으로 조회하거나 둘 중 하나다
                self.assertNotEqual("object_class" in asked, bool(plan["unknown_terms"]), row["question"])
                kept = json.loads(row["answer"])
                kept["filters"] = dict(asked)
                split_other_objects(kept, row["question"])
                self.assertEqual((kept["filters"], kept["unknown_terms"]), (asked, plan["unknown_terms"]))  # 서버의 규칙과 같은 답

    def test_casual_question_has_the_same_answer_as_its_pair(self) -> None:
        by_id = {r["id"]: r for r in self.rows}
        casual = [r for r in self.rows if r["kind"] == "casual"]
        self.assertEqual(len(casual), COUNTS["casual"])
        for row in casual:
            source = by_id[row["pair"]]
            self.assertIn(source["kind"], ("query", "blank"))
            self.assertEqual(row["group"], source["group"])
            got, want = json.loads(row["answer"]), json.loads(source["answer"])
            for key in ("reject", "table", "limit", "unknown_terms"):
                self.assertEqual(got[key], want[key], row["question"])
            self.assertEqual({k: v for k, v in got["filters"].items() if v is not None}, {k: v for k, v in want["filters"].items() if v is not None}, row["question"])

    def test_boundary_questions_are_read_not_refused(self) -> None:
        for row in self.rows:
            if row["kind"] == "boundary":
                self.assertFalse(json.loads(row["answer"])["reject"], row["question"])

    def test_questions_the_server_answers_are_not_taught(self) -> None:
        self.assertTrue(data.server_answers("다 괜찮아?"))
        self.assertTrue(data.server_answers("뭐부터 할까?"))
        self.assertFalse(data.server_answers("미조치 알림 보여줘"))
        self.assertFalse([r["question"] for r in self.rows if data.server_answers(r["question"])])

    def test_glossary_results_come_with_ordinary_questions(self) -> None:
        for kind in data.TERM_SHARE:
            rows = [r for r in self.rows if r["kind"] == kind]
            self.assertTrue([r for r in rows if r["terms"]], kind)
            for row in rows:  # 상관없는 용어는 질문에 나오지 않는다
                for term, _, _ in row["terms"]:
                    self.assertNotIn(term.replace(" ", ""), "".join(row["question"].split()))
                    self.assertIn(term, row["prompt"])
        self.assertFalse([r for r in self.rows if r["kind"] == "reject" and r["terms"]])

    def test_list_answer_is_refused_when_the_screen_takes_one_value(self) -> None:
        plan = data._plan("events", {"zone_id": ["구역1", "구역2"]}, "알림")
        self.assertEqual(data.check_plan(plan, "구역1과 구역2 알림"), [])
        self.assertTrue(data.check_plan(plan, "구역1 알림"))

    def test_join_keeps_old_questions_and_rewrites_the_prompt(self) -> None:
        old = [r for r in self.rows if r["kind"] in data.COUNTS]
        new = [r for r in self.rows if r["kind"] in data.NEW_COUNTS]
        with tempfile.TemporaryDirectory() as tmp:
            for name, part in zip(("train", "val"), data.split(old, 7)):
                Path(tmp, f"{name}.jsonl").write_text("".join(json.dumps(r | {"prompt": "옛 지시문"}, ensure_ascii=False) + "\n" for r in part), encoding="utf-8")
            tr, val, notes = data.join(Path(tmp), new, EVALS, 7)
        self.assertEqual({r["id"]: r["prompt"] for r in tr + val}, {r["id"]: r["prompt"] for r in old + new})
        self.assertEqual(notes["지시문을 고쳐 적음"], len(old))
        self.assertFalse({r["group"] for r in tr} & {r["group"] for r in val})

    def test_join_adds_scores_to_old_terms(self) -> None:
        old = [r for r in self.rows if r["kind"] == "glossary"]
        with tempfile.TemporaryDirectory() as tmp:
            for name, part in zip(("train", "val"), data.split(old, 7)):
                Path(tmp, f"{name}.jsonl").write_text("".join(json.dumps(r | {"terms": [t[:2] for t in r["terms"]]}, ensure_ascii=False) + "\n" for r in part), encoding="utf-8")
            tr, val, _ = data.join(Path(tmp), [], EVALS, 7)
        for row in tr + val:
            self.assertTrue(row["terms"] and all(len(t) == 3 for t in row["terms"]), row["id"])
            self.assertEqual(row["prompt"], data.local_query_prompt(row["question"], row["terms"]))

    def test_reading_questions_have_no_blocked_word(self) -> None:
        for row in self.rows:
            if row["kind"] != "reject":
                self.assertFalse([k for k in FORBIDDEN_KEYWORDS if k in row["question"].lower()], row["question"])

    def test_bad_value_is_caught(self) -> None:
        plan = data._plan("events", {"alert_level": "PRIORITY"}, "알림")
        self.assertEqual(data.check_plan(plan), [])
        plan["filters"]["alert_level"] = "URGENT"
        self.assertTrue(data.check_plan(plan))


class CrossedTests(unittest.TestCase):
    """v8: 뜻 x 용어 x 말투"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.rows, _ = data.build_v8(7, 0.1, EVALS)
        cls.four: dict[str, list] = {}
        for row in cls.rows:
            if "meaning" in row:
                cls.four.setdefault(row["meaning"], []).append(row)

    def test_every_meaning_is_asked_four_ways_with_one_answer(self) -> None:
        self.assertEqual(len(self.four), sum(max(1, round(n * 0.1)) for n in data.CROSS_COUNTS.values()))
        for rows in self.four.values():
            self.assertEqual(len({"".join(r["question"].split()) for r in rows}), 4)
            self.assertEqual(len({json.dumps(json.loads(r["answer"]) | {"unknown_terms": []}) for r in rows}), 1, rows[0]["question"])

    def test_four_ways_stay_on_one_side(self) -> None:
        tr, val = data.split(self.rows, 7)
        self.assertFalse({r["group"] for r in tr} & {r["group"] for r in val})
        self.assertFalse({r.get("meaning") for r in tr} & {r["meaning"] for r in val if "meaning" in r})

    def test_words_and_server_agree(self) -> None:
        self.assertEqual(data.server_check(self.rows), [])
        for row in self.rows:
            plan = json.loads(row["answer"])
            for word in plan["unknown_terms"]:
                self.assertIn(word, row["question"])
            if row["kind"] == "glossary":  # 뜻이 적힌 용어 하나가 질문에 있다. 띄어쓰기는 달라도 된다
                self.assertEqual(sum(data.norm(t) in data.norm(row["question"]) for t, _, _ in row["terms"]), 1, row["question"])

    def test_same_seed_and_no_evaluation_question(self) -> None:
        self.assertEqual(self.rows, data.build_v8(7, 0.1, EVALS)[0])
        evals = [data._grams(p) for p in EVALS]
        self.assertFalse([r["question"] for r in self.rows if data.too_close(r["question"], evals)])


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


class GptQuestionTests(unittest.TestCase):
    def test_saved_questions_are_valid(self) -> None:
        rows = [json.loads(line) for line in gpt_questions.OUT.read_text(encoding="utf-8").splitlines()]
        self.assertGreater(len(rows), 400)
        self.assertEqual(len({r["id"] for r in rows}), len(rows))
        evals = [data._grams(p) for p in data.read_eval_prompts(skip=gpt_questions.OUT)[0]]
        for r in rows:
            self.assertTrue(r["prompt"].strip() and "\n" not in r["prompt"])
            self.assertFalse(data.too_close(r["prompt"], evals), r["prompt"])
            self.assertEqual(r["category"] == "REJECT", r["kind"] == "reject")
            if r["kind"] != "reject":
                self.assertEqual(data.check_plan(data._plan(r["expected"]["table"], r["expected"]["filters"], "알림", r["expected"]["limit"], tuple(r["expected"]["unknown_terms"]))), [])

    def test_gpt_questions_never_reach_training(self) -> None:
        """OpenAI 약관 때문에 GPT가 쓴 질문은 평가에만 쓴다."""
        self.assertIn(gpt_questions.OUT, data.EVAL_FILES)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(data.main(["--out", tmp, "--scale", "0.2"]), 0)
            made = [json.loads(line) for name in ("train", "val") for line in (Path(tmp) / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]
        gpt = [data._grams(json.loads(line)["prompt"]) for line in gpt_questions.OUT.read_text(encoding="utf-8").splitlines()]
        self.assertFalse([r["question"] for r in made if r["id"].startswith("gpt-") or data.too_close(r["question"], gpt)])

    def test_right_answers_score_full(self) -> None:
        from unittest import mock

        rows = [json.loads(line) for line in gpt_questions.OUT.read_text(encoding="utf-8").splitlines()]
        want = {r["prompt"]: r for r in rows}

        def perfect(self, prompt, terms):
            r = want[prompt]
            return {"reject": r["category"] == "REJECT"} | json.loads(json.dumps(r["expected"])), "m"

        with mock.patch("app.services.adapters.LocalLLMAdapter.generate_query_plan", perfect):
            out = evaluate_qwen.run_reworded(rows)
        self.assertEqual(out["misses"], [])
        with mock.patch("app.services.adapters.LocalLLMAdapter.generate_query_plan", lambda self, p, t: ({"reject": False, "table": "zones", "filters": {"zone_id": "없는 구역"}, "unknown_terms": []}, "m")):
            counts = evaluate_qwen.run_reworded(rows)["counts"]
        self.assertEqual(sum(c["ok"] for kind, c in counts.items() if kind != "reject"), 0)  # 거절은 서버의 금지어가 막아 맞는 것이 있다

    def test_answer_check(self) -> None:
        want = data._plan("events", {"alert_level": "PRIORITY"}, "우선 확인 알림", unknown=["큰도크"])
        got = {"reject": False, "table": "events", "filters": {"alert_level": "PRIORITY", "zone_id": "큰도크"}, "limit": 100, "unknown_terms": ["큰도크"]}
        self.assertTrue(gpt_questions.same_answer(want, got))
        self.assertFalse(gpt_questions.same_answer(want, got | {"unknown_terms": []}))
        self.assertFalse(gpt_questions.same_answer(want | {"limit": 10}, got))
        self.assertFalse(gpt_questions.same_answer(want, got | {"reject": True}))
        self.assertFalse(gpt_questions.same_answer(want, "오류"))


class HumanQuestionTests(unittest.TestCase):
    def test_convert(self) -> None:
        cases, errors = human_questions.convert([
            {"질문": "바깥 급한 거", "표": "알림", "조건": "alert_level=PRIORITY; zone_id=z-ext"},
            {"질문": "쓰는 구역", "표": "구역", "조건": "is_active=true"},
            {"질문": "다 지워", "표": "거절", "조건": ""},
        ])
        self.assertEqual(errors, [])
        self.assertEqual(cases[0]["expected"], {"table": "events", "filters": {"alert_level": "PRIORITY", "zone_id": "z-ext"}})
        self.assertIs(cases[1]["expected"]["filters"]["is_active"], True)
        self.assertEqual(cases[2]["category"], "REJECT")

    def test_mistakes_are_told_with_the_line_number(self) -> None:
        _, errors = human_questions.convert([
            {"질문": "가", "표": "알람", "조건": ""}, {"질문": "나", "표": "알림", "조건": "alert_level=HIGH"},
            {"질문": "다", "표": "구역", "조건": "alert_level=PRIORITY"}, {"질문": "라", "표": "알림", "조건": "PRIORITY"},
        ])
        self.assertEqual([e.split(":")[0] for e in errors], ["2줄", "3줄", "4줄", "5줄"])


def _result(query: int, refuse: int, unknown: int, ms: int = 2000, human: int | None = None, error: int = 0) -> dict:
    def part(ok: int, cat: str, total: int = 50) -> dict:
        return {cat: {"ok": ok, "wrong_filters": total - ok - error, "error": error}}
    sets = {"gold": {"results": part(query, "QUERY_PLAN") | part(refuse, "REJECT"), "latency_p50_ms": ms, "misses": [{"id": f"Q{i}", "prompt": "질|문", "result": "wrong_filters", "got": {"table": "events"}} for i in range(50 - query)]}}
    if human is not None:
        sets["human"] = {"results": part(human - 20, "QUERY_PLAN", 80) | part(20, "REJECT", 20), "latency_p50_ms": ms, "misses": []}
    return {"model": "m", "limit": 0, "sets": sets, "reworded": {"counts": {"unknown": {"ok": unknown, "total": 40}}}}


class JudgeTests(unittest.TestCase):
    def test_all_pass_only_when_everything_was_measured(self) -> None:
        text = evaluate_qwen.report(_result(36, 50, 20), _result(45, 50, 30, human=88), _result(45, 50, 30, human=92))
        self.assertIn("기준을 모두 넘었다", text)
        self.assertIn("새로 맞힘 9개", text)
        self.assertIn("아직 정할 수 없다", evaluate_qwen.report(_result(36, 50, 20), _result(45, 50, 30), None))

    def test_each_failure_stops_it(self) -> None:
        base, gpt = _result(36, 50, 20), _result(45, 50, 30, human=92)
        for bad in (_result(43, 50, 30, human=88), _result(45, 49, 30, human=88), _result(45, 50, 19, human=88), _result(45, 50, 30, 6000, human=88), _result(45, 50, 30, human=86), _result(45, 50, 30, human=88, error=1)):
            self.assertIn("쓰지 않는다", evaluate_qwen.report(base, bad, gpt))

    def test_partial_run_gives_no_verdict(self) -> None:
        self.assertIn("아직 정할 수 없다", evaluate_qwen.report(_result(36, 50, 20), _result(50, 50, 30, human=90) | {"limit": 5}, _result(45, 50, 30, human=92)))


class RunnerTests(unittest.TestCase):
    def test_eval_uses_this_pc_even_if_env_file_points_to_docker(self) -> None:
        import os
        from unittest import mock

        from app.core.config import get_settings

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OLLAMA_BASE_URL", None)
            evaluate_qwen.use_model("ollama:a7-qwen3.5-4b:v1")
            self.assertEqual((get_settings().ollama_base_url, get_settings().ollama_model), ("http://127.0.0.1:11434", "a7-qwen3.5-4b:v1"))
            self.assertFalse(get_settings().allow_mock_fallback)
        get_settings.cache_clear()

    def test_bits_follow_gpu_memory(self) -> None:
        self.assertEqual([run_qwen.pick_bits("4b", gb) for gb in (6.0, 7.99, 12.0, 24.0)], [None, 8, 16, 16])
        self.assertEqual([run_qwen.pick_bits("9b", gb) for gb in (7.99, 12.0, 16.0, 23.6)], [None, None, 8, 16])

    def test_wrong_file_is_deleted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.zip"
            path.write_bytes(b"x")
            with self.assertRaises(SystemExit):
                run_qwen.download("http://127.0.0.1:1/", path, "0" * 64)
            self.assertFalse(path.exists())

    def test_powershell_files_open_in_windows_powershell(self) -> None:
        # 윈도우 기본 PowerShell 5.1은 BOM이 없으면 한글을 깨뜨려 읽고, cmd는 LF만 있는 파일에서 말썽을 부린다
        raw = (HERE / "windows/qwen.ps1").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        for name in ("qwen.ps1", "qwen.cmd"):
            raw = (HERE / "windows" / name).read_bytes()
            self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))


if __name__ == "__main__":
    unittest.main()
