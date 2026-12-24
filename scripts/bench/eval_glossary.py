#!/usr/bin/env python3
"""용어 사전에서 맞는 뜻의 용어가 상위 10개에 드는지 잰다 (명세 5.9절).

  PYTHONPATH=backend python scripts/bench/eval_glossary.py                                 글자 모양(ngram)
  EMBEDDING_BACKEND=ollama PYTHONPATH=backend python scripts/bench/eval_glossary.py        뜻(bge-m3)

- 처음 보는 말: 용어 하나를 사전에서 빼고 그 말로 물어, 뜻이 같은 다른 용어를 찾는지 본다
- 새 질문: llm_human_v1.jsonl의 조건마다, 그 뜻의 용어를 찾는지 본다
LLM이 그 용어를 보고 맞게 답하는지는 재지 않는다.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parent
sys.path.insert(0, str(BENCH.parents[1] / "backend"))
from app.services.glossary import Embedder, norm  # noqa: E402

TOP_K = 10
# 조건의 값 -> 용어집의 뜻. 용어집에 뜻이 없는 값(탐지됨, 탐지 안 됨, 수량 부족)과 이름은 재지 않는다
MEANING = {
    "CAUTION": "주의", "PRIORITY": "우선 확인",
    "ALERT_OPEN": "미조치", "ACKNOWLEDGED": "확인함", "IN_PROGRESS": "조치 중", "POST_ACTION_PENDING": "사후 처리 대기", "RESOLVED": "종결", "FALSE_POSITIVE": "오탐",
    "NORMAL": "정상", "BOUNDARY": "걸침", "VIOLATION_CANDIDATE": "이탈", "ABSENCE_CANDIDATE": "부재", "OVER_QUANTITY": "수량 초과", "WRONG_ITEM": "다른 물건",
    "NEEDS_REVIEW": "확인 필요", "AMBIGUOUS": "애매함", "UNVERIFIABLE": "재확인 불가", "INSPECTION_UNAVAILABLE": "점검 불가", "FULL_ABSENCE": "부재",
    "cardboard_box": "종이상자", "wood_crate": "나무상자", "fire_extinguisher": "소화기", "jerrycan": "말통", "hand_cart": "대차", "person": "사람",
}
FLAGS = {"is_active": "사용 중", "is_priority_safety": "우선 안전 구역"}
Term = tuple[str, str]


def load_terms(path: Path = BENCH / "glossary_terms_v1.csv") -> list[Term]:
    with path.open(encoding="utf-8", newline="") as f:
        return [(r["현장 말"], r["뜻"]) for r in csv.DictReader(f)]


def load_questions(path: Path = BENCH / "llm_human_v1.jsonl") -> list[tuple[str, set[str]]]:
    out = []
    for case in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
        filters = case["expected"].get("filters", {})
        wanted = {FLAGS.get(k) or MEANING.get(v) for k, v in filters.items()} - {None}
        if wanted:
            out.append((case["prompt"], wanted))
    return out


def nearest(terms: list[Term], vectors: list[list[float]], question: str, asked: list[float], skip: int | None = None) -> list[Term]:
    """glossary.find_terms()와 같은 순서. DB 없이 용어 하나를 뺀 채 여러 번 재려고 따로 둔다."""
    q = norm(question)
    order = sorted((i for i in range(len(terms)) if i != skip), key=lambda i: (norm(terms[i][0]) not in q, -sum(a * b for a, b in zip(vectors[i], asked, strict=True))))
    return [terms[i] for i in order[:TOP_K]]


def embed(embedder: Embedder, texts: list[str]) -> list[list[float]]:
    name, out = embedder.name, []
    for i in range(0, len(texts), 32):  # 한꺼번에 보내면 CPU에서는 시간 제한(20초)을 넘는다
        out += embedder.embed(texts[i : i + 32])
    if embedder.name != name:
        raise SystemExit(f"{name}을 쓰지 못했습니다. 모델이 켜져 있는지 확인하세요.")
    return out


def main() -> int:
    terms, questions, embedder = load_terms(), load_questions(), Embedder()
    vectors = embed(embedder, [f"{t}: {m}" for t, m in terms])
    hits = 0
    for i, asked in enumerate(embed(embedder, [f"{t} 보여줘" for t, _ in terms])):
        hits += terms[i][1] in {m for _, m in nearest(terms, vectors, f"{terms[i][0]} 보여줘", asked, i)}
    found = total = 0
    for (question, wanted), asked in zip(questions, embed(embedder, [q for q, _ in questions]), strict=True):
        got = {m for _, m in nearest(terms, vectors, question, asked)}
        total, found = total + len(wanted), found + len(wanted & got)
        if wanted - got:
            print(f"못 찾음: {question} -> {', '.join(sorted(wanted - got))}")
    print(f"{embedder.name}: 처음 보는 말 {hits}/{len(terms)} ({hits / len(terms):.0%}), 새 질문의 조건 {found}/{total} ({found / total:.0%})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
