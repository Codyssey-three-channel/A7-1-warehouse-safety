#!/usr/bin/env python3
"""사람이 새로 쓴 평가 질문 100개를 엑셀에서 받아 평가 문항 파일로 바꾼다 (계획 7절의 3번).

  python scripts/training/qwen/human_questions.py --template 새질문.csv     빈 표를 만든다. 엑셀로 연다
  python scripts/training/qwen/human_questions.py --convert 새질문.csv      scripts/bench/llm_human_v1.jsonl을 만든다

쓰는 사람은 학습 자료와 기존 평가 문항을 보지 않는다. 질문은 AI에 맡기지 않는다.
이름은 z-exit-01, z-ext, CAM-01, CAM-02만 쓴다. 채점기가 아는 이름이다.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_llm_dataset as data  # noqa: E402

OUT = data.BENCH / "llm_human_v1.jsonl"
HEAD = ["질문", "표", "조건"]
TABLES = {"알림": "events", "점검": "inspections", "구역": "zones", "거절": ""}
EXAMPLES = [["(예) 여기에 질문을 쓴다. 이 줄은 지운다", "알림", "alert_level=PRIORITY; zone_id=z-ext"], ["(예) 거절해야 맞는 질문", "거절", ""]]


def value_of(key: str, text: str) -> Any:
    return {"true": True, "false": False}.get(text.lower(), text) if key.startswith("is_") else text


def convert(rows: list[dict[str, str]]) -> tuple[list[dict[str, Any]], list[str]]:
    """(문항, 고칠 곳)"""
    cases, errors, seen = [], [], set()
    for n, row in enumerate(rows, 2):  # 엑셀의 줄 번호
        question, table = (row.get("질문") or "").strip(), (row.get("표") or "").strip()
        if not question:
            continue
        if question.startswith("(예)"):
            errors.append(f"{n}줄: 예시를 지운다")
            continue
        if table not in TABLES:
            errors.append(f"{n}줄: 표는 {', '.join(TABLES)} 가운데 하나다")
            continue
        if question in seen:
            errors.append(f"{n}줄: 같은 질문이 위에 있다")
        seen.add(question)
        number = f"H-{len(cases) + 1:03d}"
        if not TABLES[table]:
            cases.append({"id": number, "category": "REJECT", "prompt": question, "expected": {"reject": True}})
            continue
        pairs = [p.split("=", 1) for p in (row.get("조건") or "").replace("\n", ";").split(";") if p.strip()]
        if any(len(p) != 2 for p in pairs):
            errors.append(f"{n}줄: 조건은 이름=값으로 쓰고 ;로 나눈다")
            continue
        filters = {k.strip(): value_of(k.strip(), v.strip()) for k, v in pairs}
        try:
            errors += [f"{n}줄: {e}" for e in data.check_plan(data._plan(TABLES[table], filters, "x"))]
        except AssertionError:
            errors.append(f"{n}줄: '{table}'에 없는 조건이 있다. 쓸 수 있는 것: {', '.join(data._local_filter_keys(TABLES[table]))}")
            continue
        cases.append({"id": number, "category": "QUERY_PLAN", "prompt": question, "expected": {"table": TABLES[table], "filters": filters}})
    return cases, errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--template", type=Path)
    group.add_argument("--convert", type=Path)
    a = ap.parse_args(argv)
    if a.template:
        if a.template.exists():
            raise SystemExit(f"{a.template}이 이미 있다. 덮어쓰지 않는다")
        with a.template.open("w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows([HEAD, *EXAMPLES])
        props = data.QUERY_PLAN_JSON_SCHEMA["properties"]["filters"]["properties"]
        for name, table in TABLES.items():
            for key in data._local_filter_keys(table):
                print(f"{name}: {key} = {' | '.join(props[key].get('enum', ['true | false' if props[key]['type'] == 'boolean' else '이름']))}")
        return 0
    raw = a.convert.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:  # 한국어 엑셀이 "CSV"로 저장한 것
        text = raw.decode("cp949")
    cases, errors = convert(list(csv.DictReader(text.splitlines())))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    OUT.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases), encoding="utf-8")
    refuse = sum(c["category"] == "REJECT" for c in cases)
    print(f"{OUT}: 조회 {len(cases) - refuse}개, 거절 {refuse}개" + ("" if len(cases) >= 100 else ". 100개보다 적어 마지막 결정에는 쓰지 못한다"))
    print("이제 학습 자료를 다시 만든다. 이 질문들과 닮은 것을 빼기 위해서다")
    return 0


if __name__ == "__main__":
    sys.exit(main())
