"""용어 CSV를 한꺼번에 넣는 도구 (scripts/ops/import_glossary.py)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.models import AuditLog, GlossaryTerm
from tests.test_alert_confirm import db  # noqa: F401

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "ops" / "import_glossary.py"
_SPEC = importlib.util.spec_from_file_location("import_glossary", _PATH)
tool = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(tool)


@pytest.fixture()
def run(tmp_path, db):  # noqa: F811
    def _run(text, *flags, user="manager@local"):
        path = tmp_path / "terms.csv"
        path.write_text(text, encoding="utf-8-sig")
        code = tool.main([str(path), "--user", user, *flags])
        db.expire_all()
        return code, dict(db.execute(select(GlossaryTerm.term, GlossaryTerm.meaning)).all())

    return _run


def test_only_apply_writes_and_old_meaning_stays_unless_replace(run, db):  # noqa: F811
    first = "구분,현장 말,뜻\n용어,뒷문,북쪽 출입구\n용어,뒷 문,북쪽 출입구\n"
    assert run(first) == (0, {})
    assert run(first, "--apply") == (0, {"뒷문": "북쪽 출입구"})  # 띄어쓰기만 다른 말은 하나다
    second = "현장 말,뜻\n뒷문,남쪽 출입구\n앞문,정문\n"
    assert run(second, "--apply") == (0, {"뒷문": "북쪽 출입구", "앞문": "정문"})
    assert run(second, "--apply", "--replace")[1]["뒷문"] == "남쪽 출입구"
    assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "GLOSSARY_TERM_SAVED")) == 3


@pytest.mark.parametrize("text", ["말,뜻\n가,나\n", "현장 말,뜻\n가,나\n다,\n", "현장 말,뜻\n가,나\n가,다\n"])
def test_a_bad_line_stops_everything(run, text):
    assert run(text, "--apply") == (1, {})


def test_unknown_user_is_refused(run):
    assert run("현장 말,뜻\n가,나\n", "--apply", user="nobody@local") == (1, {})
