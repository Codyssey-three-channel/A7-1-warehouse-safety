#!/usr/bin/env python3
"""학습 전과 후, GPT를 같은 문항으로 재고 쓸지 정하는 표를 만든다 (docs/qwen_finetuning_plan.md 6절).

  PYTHONPATH=backend python scripts/training/qwen/evaluate_qwen.py --base ollama:a7-qwen3.5-4b:base --tuned ollama:a7-qwen3.5-4b:v1 --out runs/eval_qwen4b_v1
  GPT까지 재려면 --gpt를 붙인다. .env의 COPA 키를 쓰고 질문 수만큼 사용량이 차감된다

모델마다 결과를 파일로 남기고, 이미 있으면 다시 재지 않는다. 다시 재려면 그 파일을 지운다.
채점은 화면과 같은 경로(scripts/bench/eval_llm_json.py의 service)로 한다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
for folder in (ROOT / "backend", ROOT / "scripts" / "bench"):
    sys.path.insert(0, str(folder))

import eval_llm_json as bench  # noqa: E402

SETS = {"gold": "llm_gold_v1.jsonl", "unseen": "llm_unseen_v1.jsonl", "human": "llm_human_v1.jsonl"}
REWORDED = "llm_gpt_v1.jsonl"  # GPT가 쓰고 GPT가 맞힌 것만 남아 GPT에게 유리하다. GPT는 재지 않고 학습 전후만 견준다
# 계획 6절의 기준. 바꾸면 문서와 함께 바꾼다
QUERY_MIN, HUMAN_GAP, LATENCY_MS = 44, 5, 5000


def use_model(name: str) -> None:
    """ollama:<태그> 또는 api. 실패해도 모의 답으로 바꾸지 않게 한다."""
    from app.core.config import get_settings

    backend, _, model = name.partition(":")
    os.environ.update({"LLM_BACKEND": backend, "ALLOW_MOCK_FALLBACK": "false"})
    if backend == "ollama":
        os.environ["OLLAMA_MODEL"] = model
        # .env의 주소(local-llm)는 도커 안에서만 통한다. 여기서는 이 PC의 Ollama를 부른다
        os.environ.setdefault("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    get_settings.cache_clear()


def run_reworded(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """GPT가 말을 바꿔 쓴 질문. 용어 사전이 필요하고 구역 이름이 이미 별칭이라 다른 문항과 따로 잰다."""
    from app.services.adapters import LocalLLMAdapter
    from app.services.glossary import norm, use_object_names

    counts: dict[str, dict[str, int]] = {}
    misses = []
    for case in cases:
        want = case["expected"]
        try:
            # 옛 평가 파일의 terms에는 점수가 없다. 학습 자료와 같은 형식이 되게 중간값을 채운다 (v7)
            plan, _ = LocalLLMAdapter().generate_query_plan(case["prompt"], [tuple(t) if len(t) > 2 else (*t, 0.5) for t in case["terms"]])
            use_object_names(plan)
            words = sorted(norm(t) for t in plan.get("unknown_terms") or [] if isinstance(t, str))
            if case["kind"] == "unknown":  # 되묻기는 말을 돌려줬는지만 본다
                ok = plan.get("reject") is not True and words == sorted(map(norm, want["unknown_terms"]))
            else:
                filters = {k: v for k, v in (plan.get("filters") or {}).items() if v is not None}
                ok = bench.judge_service(case, {"plan": plan | {"filters": filters}}) == "ok"
            got: Any = plan
        except RuntimeError as exc:
            ok, got = False, str(exc)
        group = counts.setdefault(case["kind"], {"ok": 0, "total": 0})
        group["ok"] += ok
        group["total"] += 1
        if not ok:
            misses.append({"id": case["id"], "prompt": case["prompt"], "expected": want, "got": got})
    return {"counts": counts, "misses": misses}


def measure(name: str, limit: int) -> dict[str, Any]:
    use_model(name)
    bench.ask_service("알림 보여줘")  # 모델을 올리는 시간은 답 시간에 넣지 않는다
    out: dict[str, Any] = {"model": name, "measured_at": time.strftime("%Y-%m-%d %H:%M"), "limit": limit, "sets": {}}
    for key, file in SETS.items():
        path = bench.DEFAULT_GOLD_PATH.with_name(file)
        if path.exists():
            cases = bench.load_gold_cases(path)
            out["sets"][key] = bench.run_service(cases[:limit] if limit else cases, 1)
            print(f"{name} {key}: {out['sets'][key]['results']}", flush=True)
    path = bench.DEFAULT_GOLD_PATH.with_name(REWORDED)
    if name != "api" and path.exists():
        cases = bench.load_gold_cases(path)
        out["reworded"] = run_reworded(cases[:limit] if limit else cases)
        print(f"{name} 말 바꾼 질문: {out['reworded']['counts']}", flush=True)
    return out


def score(result: dict[str, Any] | None, key: str, query: bool) -> tuple[int, int] | None:
    """(맞은 것, 전체). query가 False면 거절해야 하는 문항."""
    if not result or key not in result["sets"]:
        return None
    groups = [g for cat, g in result["sets"][key]["results"].items() if (cat == "QUERY_PLAN") is query]
    return sum(g.get("ok", 0) for g in groups), sum(sum(g.values()) for g in groups)


def whole(result: dict[str, Any] | None, key: str) -> tuple[int, int] | None:
    a, b = score(result, key, True), score(result, key, False)
    return (a[0] + b[0], a[1] + b[1]) if a and b else None


def reworded(result: dict[str, Any] | None, *kinds: str) -> tuple[int, int] | None:
    counts = ((result or {}).get("reworded") or {}).get("counts", {})
    found = [counts[k] for k in kinds if k in counts]
    return (sum(c["ok"] for c in found), sum(c["total"] for c in found)) if found else None


def judge(base: dict[str, Any], tuned: dict[str, Any], gpt: dict[str, Any] | None) -> list[tuple[str, str, str, bool | None]]:
    """(항목, 기준, 잰 값, 통과). 재지 못한 것은 None이다. 못 잰 것을 통과로 치지 않는다."""
    show = lambda s: f"{s[0]}/{s[1]}" if s else "못 잼"  # noqa: E731
    refuse, query = score(tuned, "gold", False), score(tuned, "gold", True)
    human, human_gpt = whole(tuned, "human"), whole(gpt, "human")
    before, after = reworded(base, "unknown"), reworded(tuned, "unknown")
    speed = tuned["sets"].get("gold", {}).get("latency_p50_ms")
    errors = sum(g.get("error", 0) for s in tuned["sets"].values() for g in s["results"].values())
    full = not tuned.get("limit")  # 일부만 쟀으면 정하는 데 쓰지 않는다
    return [
        ("거절 50개", "50개 모두", show(refuse), refuse[0] == refuse[1] == 50 if refuse and full else None),
        ("조회 50개", f"{QUERY_MIN}개 이상", show(query), query[0] >= QUERY_MIN if query and full else None),
        ("새로 쓴 100개", f"GPT보다 {HUMAN_GAP}개 넘게 뒤지지 않음", f"{show(human)} (GPT {show(human_gpt)})",
         human_gpt[0] - human[0] <= HUMAN_GAP if human and human_gpt and human[1] >= 100 and full else None),
        ("모르는 말", "학습 전보다 나빠지지 않음", f"{show(after)} (전 {show(before)})", after[0] >= before[0] if before and after and full and not base.get("limit") else None),
        ("답 시간", f"보통 {LATENCY_MS / 1000:g}초 안", f"{speed / 1000:.1f}초" if speed else "못 잼", speed <= LATENCY_MS if speed and full else None),
        ("답하지 못한 문항", "0개", str(errors), errors == 0),
    ]


def report(base: dict[str, Any], tuned: dict[str, Any], gpt: dict[str, Any] | None) -> str:
    rows = judge(base, tuned, gpt)
    mark = {True: "통과", False: "**못 넘음**", None: "정하지 못함"}
    verdict = "쓰지 않는다" if any(r[3] is False for r in rows) else "아직 정할 수 없다. 재지 못한 것이 있다" if any(r[3] is None for r in rows) else "기준을 모두 넘었다. 기본으로 쓸지는 회의에서 정한다"
    out = ["# Qwen3.5 파인튜닝 평가", "", f"**결론: {verdict}**", "", "| | 기준 | 잰 값 | 결과 |", "|---|---|---|---|"]
    out += [f"| {a} | {b} | {c} | {mark[d]} |" for a, b, c, d in rows]
    models = [("학습 전", base), ("학습 후", tuned)] + ([("GPT", gpt)] if gpt else [])
    cell = lambda s: f"{s[0]}/{s[1]}" if s else "-"  # noqa: E731
    out += ["", "## 점수", "", "| | 모델 | 조회 50 | 거절 50 | 새 질문 20 | 새로 쓴 100 | 말 바꾼 조회 | 말 바꾼 거절 | 모르는 말 | 용어 사전 | 답 시간(보통) |", "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for label, m in models:
        ms = m["sets"].get("gold", {}).get("latency_p50_ms", 0)
        out.append(f"| {label} | `{m['model']}` | {cell(score(m, 'gold', True))} | {cell(score(m, 'gold', False))} | {cell(whole(m, 'unseen'))} | {cell(whole(m, 'human'))} | {cell(reworded(m, 'query', 'blank'))} | {cell(reworded(m, 'reject'))} | {cell(reworded(m, 'unknown'))} | {cell(reworded(m, 'glossary'))} | {ms / 1000:.1f}초 |")
    out += ["", "말 바꾼 질문(조회, 거절, 모르는 말, 용어 사전)은 GPT가 쓰고 GPT가 맞힌 것만 남긴 자료다. 학습 전후를 견주는 데만 쓰고 GPT는 재지 않는다. 틀린 문항과 점수를 학습 자료를 고르거나 만드는 데 쓰지 않는다."]

    def missed(m: dict[str, Any]) -> dict[str, dict[str, Any]]:
        return {x["id"]: x for s in m["sets"].values() for x in s["misses"]}

    before, after = missed(base), missed(tuned)
    fixed, broke = sorted(before.keys() - after.keys()), sorted(after.keys() - before.keys())
    out += ["", "## 달라진 문항", "", f"- 새로 맞힘 {len(fixed)}개: {', '.join(fixed) or '없음'}", f"- **새로 틀림 {len(broke)}개**: {', '.join(broke) or '없음'}", "", "## 학습 후에도 틀린 문항", "", "| 번호 | 질문 | 틀린 모양 | 답 |", "|---|---|---|---|"]
    clean = lambda v: re.sub(r"\s+", " ", v if isinstance(v, str) else json.dumps({k: v.get(k) for k in ("table", "filters", "unknown_terms")} if isinstance(v, dict) else v, ensure_ascii=False)).replace("|", "\\|")  # noqa: E731
    out += [f"| {i} | {clean(x['prompt'])} | {x['result']} | {clean(x['got'])} |" for i, x in sorted(after.items())]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, help="학습 전. 예: ollama:a7-qwen3.5-4b:base")
    ap.add_argument("--tuned", required=True, help="학습 후. 예: ollama:a7-qwen3.5-4b:v1")
    ap.add_argument("--gpt", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="문항을 이만큼만 (도구 시험용. 결론을 내지 않는다)")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    results = {}
    for role, name in (("base", a.base), ("tuned", a.tuned), *([("gpt", "api")] if a.gpt else [])):
        path = a.out / f"{re.sub(r'[^A-Za-z0-9._-]', '_', name)}{f'_{a.limit}' if a.limit else ''}.json"
        if not path.exists():
            path.write_text(json.dumps(measure(name, a.limit), ensure_ascii=False, indent=2), encoding="utf-8")
        results[role] = json.loads(path.read_text(encoding="utf-8"))
    text = report(results["base"], results["tuned"], results.get("gpt"))
    (a.out / "report.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
