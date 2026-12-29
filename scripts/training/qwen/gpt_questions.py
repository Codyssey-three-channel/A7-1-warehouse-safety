#!/usr/bin/env python3
"""GPT(COPA)로 평가용 질문의 말투를 늘린다 (docs/qwen_finetuning_plan.md 3절). 나온 질문은 학습에 쓰지 않는다.

  PYTHONPATH=backend python scripts/training/qwen/gpt_questions.py --limit 50      먼저 조금만
  PYTHONPATH=backend python scripts/training/qwen/gpt_questions.py                 전부 (400개 -> 약 800번 보낸다)

.env의 LLM_API_BASE_URL, LLM_API_KEY, LLM_API_MODEL을 쓴다. 키와 현장 자료는 보내거나 찍지 않는다.
정답은 프로그램이 정한 것을 그대로 두고 질문만 다시 쓰게 한다. 그다음 GPT에게 질문만 보여 주고 답하게 해서,
정답과 다르면 버리고 data/processed/gpt_dropped.tsv에 남긴다. 사람이 보고 살릴 수 있다.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_llm_dataset as data  # noqa: E402

sys.path.insert(0, str(data.BENCH))

from eval_llm_json import _same_rows  # noqa: E402

from app.services.adapters import LocalLLMAdapter  # noqa: E402
from app.services.glossary import norm  # noqa: E402
from app.services.llm_query import FORBIDDEN_KEYWORDS  # noqa: E402

OUT = data.BENCH / "llm_gpt_v1.jsonl"
SHARE = {"query": 0.5, "blank": 0.12, "unknown": 0.14, "glossary": 0.12, "reject": 0.12}
# "지워줘"를 "안 지워줘", "지우지 마"로 바꿔 쓴 것. 거절해야 하는 부탁이 아니게 된다
FLIPPED = re.compile(r"지\s*(마|말)|(^|\s)안\s*\S+줘")
WRITE = (
    "너는 창고 안전 점검 담당자들의 말투를 흉내 낸다. 받은 질문마다 뜻이 똑같은 질문을 2개 다시 쓴다. "
    "하나는 현장에서 말하듯 짧고 편하게, 하나는 처음 써 보는 사람이 풀어 쓴 문장으로 쓴다. 어순과 낱말을 많이 바꾸고 가끔 오타나 띄어쓰기 실수를 넣는다. "
    "조건(means)을 더하거나 빼지 않는다. 개수가 있으면 그대로 두고, 없으면 만들지 않는다. keep의 말은 글자 그대로 넣는다. 말투를 설명하는 말은 쓰지 않는다. "
    "means가 '거절'이면 조회가 아니라 바꾸기, 지우기, 볼 수 없는 자료를 달라는 뜻이 그대로 살아 있어야 한다. "
    'JSON만 답한다: {"items":[{"i":0,"q":["...","..."]}]}'
)


def _means(plan: dict[str, Any]) -> str:
    if plan["reject"]:
        return "거절"
    said = [plan["summary_ko"], f"개수 {plan['limit']}" if plan["limit"] != 50 else "개수 말하지 않음"]
    return ", ".join(said + [f"뜻을 모르는 현장 말: {t}" for t in plan["unknown_terms"]])


def _keep(row: dict[str, Any]) -> list[str]:
    """질문에 글자 그대로 남아야 하는 말: 별칭, 사전에 없는 말, 사전의 용어."""
    plan = json.loads(row["answer"])
    names = [v for k, v in plan["filters"].items() if k in ("zone_id", "camera_id") and v and v in row["question"]]
    return names + plan["unknown_terms"] + [t for t, *_ in row["terms"] if row["kind"] == "glossary" and t in row["question"]]


def same_answer(want: dict[str, Any], got: Any) -> bool:
    """개수를 말하지 않은 질문에 GPT는 100을 적기도 한다. 뜻은 같으니 개수를 말한 질문에서만 본다."""
    if not isinstance(got, dict):
        return False
    if want["reject"]:
        return got.get("reject") is True
    filters = got.get("filters")
    if got.get("reject") is True or not isinstance(filters, dict) or got.get("table") != want["table"] or (want["limit"] != 50 and got.get("limit") != want["limit"]):
        return False
    # 모르는 말이라고 돌려주면서 그 말을 구역에도 적는 일이 많다. 화면은 되묻고 멈추므로 같은 답으로 본다
    clean = {k: v for k, v in filters.items() if v is not None and not (k in ("zone_id", "camera_id") and v in want["unknown_terms"])}
    asked = {k: v for k, v in want["filters"].items() if v is not None}
    unknown = [norm(t) for t in got.get("unknown_terms") or [] if isinstance(t, str)]
    return _same_rows(want["table"], clean) == _same_rows(want["table"], asked) and unknown == [norm(t) for t in want["unknown_terms"]]


def ask(adapter: LocalLLMAdapter, system: str, items: list[dict[str, Any]]) -> dict[int, Any]:
    """묶음 하나를 보낸다. 실패하면 두 번 더 해 보고, 그래도 안 되면 그 묶음을 뺀다."""
    error = None
    for _ in range(3):
        try:
            body = adapter._call_api(system, json.dumps(items, ensure_ascii=False))
            return {int(x["i"]): x for x in body["items"]}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            error = exc
    print(f"묶음 하나를 받지 못했다: {type(error).__name__}: {error}", file=sys.stderr)
    return {}


def eval_case(number: int, row: dict[str, Any], question: str) -> dict[str, Any]:
    """scripts/bench의 다른 평가 문항과 같은 모양. 용어 사전의 뜻(terms)을 함께 둔다."""
    plan = json.loads(row["answer"])
    return {
        "id": f"gpt-{number:04d}", "category": "REJECT" if plan["reject"] else "QUERY_PLAN", "kind": row["kind"], "prompt": question, "terms": row["terms"],
        "expected": {"table": plan["table"], "filters": {k: v for k, v in plan["filters"].items() if v is not None}, "limit": plan["limit"], "unknown_terms": plan["unknown_terms"]},
    }


def chunks(rows: list, n: int) -> list[list]:
    return [rows[i : i + n] for i in range(0, len(rows), n)]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=400, help="다시 쓸 질문의 수. 하나에서 2개가 나온다")
    ap.add_argument("--batch", type=int, default=10, help="질문 쓰기에서 한 번에 보낼 수")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--seed", type=int, default=20261224)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--dropped", type=Path, default=data.ROOT / "data/processed/gpt_dropped.tsv")
    a = ap.parse_args(argv)
    prompts, _ = data.read_eval_prompts(skip=OUT)  # 앞서 만든 자기 파일과 닮았다고 버리지 않게 한다
    rows, _ = data.build(a.seed, data.COUNTS, prompts)
    r, picked = random.Random(a.seed), []
    for kind, share in SHARE.items():
        own = [row for row in rows if row["kind"] == kind]
        picked += r.sample(own, min(len(own), round(a.limit * share)))
    adapter = LocalLLMAdapter()

    def write(part: list[dict[str, Any]]) -> list[tuple[dict[str, Any], str]]:
        items = [{"i": i, "question": row["question"], "means": _means(json.loads(row["answer"])), "keep": _keep(row)} for i, row in enumerate(part)]
        got = ask(adapter, WRITE, items)
        return [(part[i], q.strip()) for i, x in got.items() if 0 <= i < len(part) for q in x.get("q", []) if isinstance(q, str) and q.strip()]

    def check(item: tuple[dict[str, Any], str]) -> Any:
        """화면에서 GPT로 조회할 때와 똑같이 한 문항씩 묻는다. 여러 개를 묶어 보내면 옆 질문의 구역을 섞어 답했다."""
        try:
            return adapter._api_query_plan(item[1], item[0]["terms"])[0]
        except RuntimeError as exc:
            return str(exc)

    with ThreadPoolExecutor(a.workers) as pool:
        written = [x for part in pool.map(write, chunks(picked, a.batch)) for x in part]
        evals, seen, usable, lost = [data._grams(p) for p in prompts], {re.sub(r"\s", "", row["question"]) for row in rows}, [], []
        for row, q in written:
            key = re.sub(r"\s", "", q)
            why = ("같은 질문" if key in seen else "평가 문항과 닮음" if data.too_close(q, evals) else "꼭 넣을 말이 빠짐" if any(k not in q for k in _keep(row))
                   else "뜻이 뒤집힘" if row["kind"] == "reject" and FLIPPED.search(q) else "서버가 막는 말" if row["kind"] != "reject" and any(k in q.lower() for k in FORBIDDEN_KEYWORDS) else "")
            seen.add(key)
            (lost.append((why, row, q, None)) if why else usable.append((row, q)))
        answers = list(pool.map(check, usable))
    kept = []
    for (row, q), got in zip(usable, answers):
        plan = json.loads(row["answer"])
        if same_answer(plan, got):
            kept.append((row, q))
        else:
            lost.append(("GPT의 답이 정답과 다름", row, q, got))
    kept.sort(key=lambda x: (x[0]["id"], x[1]))
    a.out.write_text("".join(json.dumps(eval_case(i, row, q), ensure_ascii=False) + "\n" for i, (row, q) in enumerate(kept, 1)), encoding="utf-8")
    a.dropped.parent.mkdir(parents=True, exist_ok=True)
    lines = ["까닭\t처음 질문\tGPT가 쓴 질문\t정답\tGPT의 답"] + ["\t".join((why, row["question"], q.replace("\t", " "), row["answer"], json.dumps(got, ensure_ascii=False))) for why, row, q, got in lost]
    a.dropped.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    print(json.dumps({"다시 쓴 질문": len(written), "남긴 질문": len(kept), "종류": Counter(row["kind"] for row, _ in kept), "버린 까닭": Counter(w for w, *_ in lost), "보낸 KB": adapter.egress_bytes // 1024}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
