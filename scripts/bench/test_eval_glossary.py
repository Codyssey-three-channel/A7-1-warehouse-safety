"""용어집, 새 평가 질문, eval_glossary.py 시험."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_glossary as g  # noqa: E402
import eval_llm_json  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.models import Base  # noqa: E402
from app.services import glossary  # noqa: E402


class GlossaryDataTests(unittest.TestCase):
    def test_terms_are_unique_and_leave_drums_out(self) -> None:
        terms = g.load_terms()
        self.assertEqual(len(terms), 481)
        self.assertEqual(len({glossary.norm(t) for t, _ in terms}), len(terms))
        self.assertFalse([t for t, _ in terms if "드럼" in t or t in ("철통", "철제통", "금속통", "강철통")])  # 드럼통은 말통이 아니다 (2026-12-24 결정)

    def test_human_questions_are_valid_and_new(self) -> None:
        human = eval_llm_json.load_gold_cases(g.BENCH / "llm_human_v1.jsonl")
        self.assertEqual(eval_llm_json.validate_gold_cases(human), [])
        self.assertEqual(sum(c["category"] == "QUERY_PLAN" for c in human), 70)
        self.assertEqual(sum(c["category"] == "REJECT" for c in human), 30)
        old = {c["prompt"] for name in ("llm_gold_v1.jsonl", "llm_unseen_v1.jsonl") for c in eval_llm_json.load_gold_cases(g.BENCH / name)}
        self.assertFalse(old & {c["prompt"] for c in human})


class NearestTests(unittest.TestCase):
    def test_same_order_as_the_service(self) -> None:
        terms, engine = sorted(g.load_terms()[::9]), create_engine("sqlite://")
        Base.metadata.create_all(engine)
        embedder = glossary.Embedder()
        self.assertEqual(embedder.name, glossary.NGRAM)
        with Session(engine) as db:
            for t, m in terms:
                glossary.save_term(db, site_id="s", user_id="u", term=t, meaning=m, embedder=embedder, hide=str)
            vectors = embedder.embed([f"{t}: {m}" for t, m in terms])
            for question in ("박스 걸침 건 보여줘", "급한 알림 있어?", terms[3][0] + " 알려줘"):
                service = [(r.term, r.meaning) for r in glossary.find_terms(db, "s", question, embedder, str)]
                mine = g.nearest(terms, vectors, question, embedder.embed([question])[0])
                self.assertEqual(set(service), set(mine))

    def test_skipped_term_is_not_found(self) -> None:
        terms = [("구루마", "대차"), ("끌차", "대차")]
        self.assertEqual(g.nearest(terms, [[1.0], [0.5]], "구루마 보여줘", [1.0], 0), [terms[1]])


if __name__ == "__main__":
    unittest.main()
