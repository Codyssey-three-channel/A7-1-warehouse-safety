#!/usr/bin/env python3
"""CSV에 적은 현장 용어를 용어 사전에 한꺼번에 넣는다. CSV에는 '현장 말'과 '뜻' 칸이 있어야 한다.

  PYTHONPATH=backend python scripts/ops/import_glossary.py 용어.csv --user 로그인이메일          # 무엇이 들어갈지 보기만 한다
  PYTHONPATH=backend python scripts/ops/import_glossary.py 용어.csv --user 로그인이메일 --apply  # 넣는다

이미 있는 말은 뜻이 달라도 그대로 둔다. 바꾸려면 --replace를 붙인다. 잘못된 줄이 하나라도 있으면 아무것도 넣지 않는다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from sqlalchemy import select

from app.api.reports_admin import GlossaryTermBody, _names_to_hide
from app.core import database
from app.models import GlossaryTerm, User
from app.services import glossary
from app.services.approval_service import write_audit
from app.services.llm_query import Aliases


def read_terms(path: Path) -> tuple[list[tuple[str, str]], list[str]]:
    """(용어, 뜻) 목록과 잘못된 줄의 설명."""
    terms, errors, seen = [], [], {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not {"현장 말", "뜻"} <= set(reader.fieldnames or ()):
            return [], ["'현장 말'과 '뜻' 칸이 없습니다"]
        for row in reader:
            term, meaning = (row["현장 말"] or "").strip(), (row["뜻"] or "").strip()
            try:
                GlossaryTermBody(term=term, meaning=meaning)
            except ValueError:
                errors.append(f"{reader.line_num}줄: 비었거나 너무 깁니다 (말 60자, 뜻 300자까지)")
                continue
            key = glossary.norm(term)
            if key not in seen:
                seen[key] = meaning
                terms.append((term, meaning))
            elif seen[key] != meaning:
                errors.append(f"{reader.line_num}줄: '{term}'의 뜻이 두 가지입니다")
    return terms, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--user", required=True, metavar="이메일", help="넣는 사람. 이 사람의 사업장에 넣고 감사 기록에 남긴다")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args(argv)

    terms, errors = read_terms(args.csv)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    with database.SessionLocal() as db:
        users = list(db.scalars(select(User).where(User.email == args.user, User.is_active)))
        if len(users) != 1:
            print(f"사용자를 하나로 정할 수 없습니다 ({len(users)}명)", file=sys.stderr)
            return 1
        site_id, user_id = users[0].site_id, users[0].id
        old = {t.term_key: t.meaning for t in db.scalars(select(GlossaryTerm).where(GlossaryTerm.site_id == site_id))}
        new = [(t, m) for t, m in terms if glossary.norm(t) not in old]
        changed = [(t, m) for t, m in terms if old.get(glossary.norm(t), m) != m]
        print(f"새 용어 {len(new)}개, 뜻이 다른 용어 {len(changed)}개, 이미 같은 용어 {len(terms) - len(new) - len(changed)}개")
        for term, meaning in changed:
            print(f"  {term}: 지금 '{old[glossary.norm(term)]}' / CSV '{meaning}'")
        if not args.apply:
            print("보기만 했습니다. 넣으려면 --apply를 붙이세요.")
            return 0
        embedder = glossary.get_embedder()
        hide = Aliases(_names_to_hide(db, site_id) if embedder.backend == "api" else {}).hide
        todo = new + (changed if args.replace else [])
        for term, meaning in todo:
            row, before = glossary.save_term(db, site_id=site_id, user_id=user_id, term=term, meaning=meaning, embedder=embedder, hide=hide)
            write_audit(
                db, site_id=site_id, actor_user_id=user_id, action="GLOSSARY_TERM_SAVED", resource_type="GLOSSARY_TERM", resource_id=row.id,
                before_json={"meaning": before} if before is not None else None, after_json={"term": row.term, "meaning": row.meaning},
            )
        db.commit()
        print(f"{len(todo)}개를 넣었습니다. 찾는 방식: {embedder.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
