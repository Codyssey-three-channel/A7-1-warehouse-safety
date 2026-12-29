"""현장 용어 사전 (통합 명세 5.9). 질문에 가까운 용어를 임베딩으로 찾아 LLM에 함께 준다.

EMBEDDING_BACKEND
- ngram : 설치할 것이 없다. 글자 모양이 비슷한 말만 찾는다 (뜻은 모른다)
- ollama: 우리 PC나 서버의 임베딩 모델. 뜻이 비슷한 말을 찾는다
- api   : OpenAI 호환 /embeddings. 용어와 질문이 밖으로 나가므로 이름을 별칭으로 바꿔 보낸다
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

from __future__ import annotations

import json
import logging
import math
import re
import urllib.request
import zlib
from collections.abc import Callable, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import utcnow
from app.models import GlossaryGap, GlossaryTerm

log = logging.getLogger(__name__)
NGRAM = "ngram"
# 같은 물건의 다른 이름 (5.9절). 사업장에서만 쓰는 이름은 여기가 아니라 용어 사전에 등록한다. 첫 이름이 대표다
OBJECT_NAMES: dict[str, tuple[str, ...]] = {
    "cardboard_box": ("종이 상자", "상자", "박스", "골판지 상자", "카톤"),
    "wood_crate": ("나무 상자", "목상자", "나무 박스"),
    "fire_extinguisher": ("소화기",),
    "jerrycan": ("말통", "약품통", "제리캔", "석유통"),
    "hand_cart": ("대차", "끌차", "핸드카트", "손수레", "구루마"),
    "person": ("사람", "작업자"),
}
# 이름이 비슷하지만 다른 물건 (팔레트와 드럼통은 2026-12-24, 자키는 2026-12-25 결정). 왼쪽 물건의 개수로 답하면 안 된다.
# 자키(핸드 파렛트)는 학습 자료에서 대차로 묶여 있어 사진에서는 대차로 찾을 수 있다. 막힌 비상구를 놓치지 않게 그대로 둔다
OTHER_OBJECTS: dict[str, tuple[str, ...]] = {
    "wood_crate": ("팔레트",),
    "hand_cart": ("자키", "팔레트"),
    "cardboard_box": ("팔레트",),
    "jerrycan": ("드럼통", "드럼"),
}
_PALLET = re.compile("파레트|파렛트|빠레트|빠렛트|팔렛트|팔렛|파렛|빠렛")
_DIM = 256
_BATCH = 32  # 한 번에 임베딩할 글 수. 용어 500개를 한꺼번에 보내면 CPU에서 30초가 넘어 시간 초과로 실패한다
# 날짜와 시간 표현은 사전에 넣을 말이 아니다. 기간은 date_range.py가 읽는다
_DATE = re.compile(r"(오늘|어제|그제|그저께|금일|작일|최근|방금|이번|지난|저번|올해|작년|\d+(년|월|일|시|분|주|개월|시간))(주|달|월|해|년|\d+|일|동안|간|이내|전)*")


def norm(text: str) -> str:
    """띄어쓰기와 대소문자만 다른 말은 같은 말로 본다."""
    return "".join(text.split()).casefold()


def _unit(v: list[float]) -> list[float]:
    size = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / size for x in v]


def _ngram(text: str) -> list[float]:
    t, v = f" {norm(text)} ", [0.0] * _DIM
    for n in (2, 3):
        for i in range(len(t) - n + 1):
            v[zlib.crc32(t[i : i + n].encode()) % _DIM] += 1.0
    return _unit(v)


_CLASS_OF = {norm(name): cls for cls, names in OBJECT_NAMES.items() for name in names}


def class_of(name: str) -> str | None:
    """사람이 부르는 이름이 모델이 배운 종류면 그 종류."""
    return _CLASS_OF.get(norm(name))


def use_object_names(plan: dict) -> None:
    """이미 아는 물건 이름을 LLM이 모르는 말로 돌려주면 물건 조건으로 바꾼다. 조건을 잃은 채 조회하지 않게 한다."""
    reported, filters = plan.get("unknown_terms"), plan.get("filters")
    if not isinstance(reported, list) or not isinstance(filters, dict) or plan.get("table") != "events":
        return
    known = {t: _CLASS_OF[norm(t)] for t in reported if isinstance(t, str) and norm(t) in _CLASS_OF}
    if len(set(known.values())) != 1:
        return
    (cls,) = set(known.values())
    given = filters.setdefault("object_class", cls)
    if cls in (given if isinstance(given, list) else [given]):
        plan["unknown_terms"] = [t for t in reported if t not in known]


_NAMES = "|".join(r"\s*".join(map(re.escape, n.split())) for n in sorted((n for names in OBJECT_NAMES.values() for n in names), key=len, reverse=True))
_JOINED = re.compile(rf"(?:{_NAMES})(?:\s*(?:이랑|랑|와|과|하고|이나|나|및|또는|,)\s*(?:{_NAMES}))+(?!\s*(?:말고|빼고|제외))")


def add_joined_objects(plan: dict, question: str) -> None:
    """"소화기랑 말통"처럼 이어서 말한 물건을 LLM이 하나만 조건으로 적으면 나머지도 더한다. 물건 조건이 없으면 두지 않는다."""
    filters = plan.get("filters")
    given = filters.get("object_class") if isinstance(filters, dict) else None
    if not given:
        return
    classes = list(given) if isinstance(given, list) else [given]
    for joined in _JOINED.findall(question):
        said = list(dict.fromkeys(_CLASS_OF[norm(n)] for n in re.findall(_NAMES, joined)))
        if any(c in classes for c in said):
            classes += [c for c in said if c not in classes]
    if len(classes) > 1:
        filters["object_class"] = classes


def split_other_objects(plan: dict, question: str, explained: Iterable[str] = ()) -> None:
    """팔레트를 나무상자로, 드럼통을 말통으로, 자키를 대차로 바꿔 조회하지 않는다. 모르는 말로 돌려 사용자에게 묻는다."""
    filters = plan.get("filters")
    cls = filters.get("object_class") if isinstance(filters, dict) else None
    if isinstance(cls, list):  # 목록이면 물건마다 본다. 다른 물건을 뜻한 것만 뺀다
        kept = []
        for one in cls:
            trial = {**plan, "filters": {"object_class": one}}
            split_other_objects(trial, question, explained)
            plan["unknown_terms"] = trial.get("unknown_terms", [])
            kept += [one] if "object_class" in trial["filters"] else []
        filters["object_class"] = kept
        if not kept:
            del filters["object_class"]
        return
    if not isinstance(cls, str) or cls not in OTHER_OBJECTS:
        return
    words = re.findall(r"\S+", question)
    q, known = _PALLET.sub("팔레트", norm(question)), [_PALLET.sub("팔레트", norm(n)) for n in OBJECT_NAMES[cls]]
    if any(n in q for n in known):  # "팔레트 위의 나무 상자"는 그 물건을 묻는 말이 맞다
        return
    other = next((o for o in OTHER_OBJECTS[cls] if o in q), None)
    if other is None or any(other in _PALLET.sub("팔레트", norm(t)) for t in explained):
        return
    del filters["object_class"]
    said = next((m[0] for w in words if (m := re.search(f"{_PALLET.pattern}|{other}", w))), other)
    reported = plan.get("unknown_terms")
    reported = reported if isinstance(reported, list) else []
    plan["unknown_terms"] = reported if any(isinstance(t, str) and norm(said) in norm(t) for t in reported) else [*reported, said]


class Embedder:
    """글 목록을 숫자 목록으로 바꾼다. 모델이 꺼져 있으면 ngram으로 대신해 질문 조회가 멈추지 않는다."""

    def __init__(self, *, http_post_json: Callable[[str, bytes], dict] | None = None) -> None:
        self.settings = get_settings()
        self._http_post_json = http_post_json
        self.backend = self.settings.embedding_backend.lower()
        if self.backend not in (NGRAM, "ollama", "api"):
            raise RuntimeError(f"지원하지 않는 EMBEDDING_BACKEND 입니다: {self.settings.embedding_backend!r}")
        self.egress_bytes = 0

    @property
    def name(self) -> str:
        return NGRAM if self.backend == NGRAM else f"{self.backend}:{self.settings.embedding_model}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if self.backend != NGRAM:
            try:
                return [v for i in range(0, len(texts), _BATCH) for v in self._remote(texts[i : i + _BATCH])]
            except (OSError, ValueError, KeyError, TypeError) as exc:
                log.warning("임베딩 모델을 쓰지 못해 글자 모양으로 찾습니다: %s: %s", type(exc).__name__, exc)
                self.backend = NGRAM  # 이 요청 동안은 다시 부르지 않는다
        return [_ngram(t) for t in texts]

    def _remote(self, texts: list[str]) -> list[list[float]]:
        s = self.settings
        payload = json.dumps({"model": s.embedding_model, "input": texts}, ensure_ascii=False).encode()
        headers = {"Content-Type": "application/json", "User-Agent": "safety-cv/1.0"}
        if self.backend == "api":
            base = s.embedding_api_base_url or s.llm_api_base_url
            if not base.startswith("https://"):
                raise ValueError("EMBEDDING_API_BASE_URL은 https 주소여야 합니다")
            url = f"{base.rstrip('/')}/embeddings"
            headers["Authorization"] = f"Bearer {s.embedding_api_key or s.llm_api_key}"
            self.egress_bytes += len(payload)
        else:
            url = f"{s.ollama_base_url.rstrip('/')}/api/embed"
        if self._http_post_json is not None:
            body = self._http_post_json(url, payload)
        else:
            req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=20) as resp:
                body = json.loads(resp.read().decode())
        vectors = [d["embedding"] for d in sorted(body["data"], key=lambda d: d["index"])] if self.backend == "api" else body["embeddings"]
        if len(vectors) != len(texts) or not all(vectors):
            raise ValueError("임베딩 개수가 보낸 글의 개수와 다릅니다")
        return [_unit([float(x) for x in v]) for v in vectors]


_EMBEDDER_FACTORY: Callable[[], Embedder] = Embedder


def set_embedder_factory(factory: Callable[[], Embedder] | None) -> None:
    global _EMBEDDER_FACTORY
    _EMBEDDER_FACTORY = factory or Embedder


def get_embedder() -> Embedder:
    return _EMBEDDER_FACTORY()


def _text(row: GlossaryTerm, hide: Callable[[str], str]) -> str:
    return hide(f"{row.term}: {row.meaning}")


def find_terms(db: Session, site_id: str, question: str, embedder: Embedder, hide: Callable[[str], str]) -> list[GlossaryTerm]:
    """질문에 그대로 나온 용어를 먼저, 그다음 임베딩이 가까운 순서로 GLOSSARY_TOP_K개."""
    rows = list(db.scalars(select(GlossaryTerm).where(GlossaryTerm.site_id == site_id).order_by(GlossaryTerm.term)))
    top_k = get_settings().glossary_top_k
    if len(rows) <= top_k:
        return rows  # 전부 줄 수 있으면 고를 필요가 없다
    # 임베딩 모델을 바꿨으면 예전 값과 비교할 수 없다. 다시 만든다
    stale = [r for r in rows if r.embedding_model != embedder.name]
    texts = [_text(r, hide) for r in stale] + [hide(question)]
    *fresh, asked = embedder.embed(texts)
    for row, vector in zip(stale, fresh, strict=True):
        row.embedding_json, row.embedding_model = vector, embedder.name
    if any(r.embedding_model != embedder.name for r in rows):  # 도중에 모델이 꺼져 ngram으로 바뀌었다. 저장한 값은 두고 이번만 ngram으로 견준다
        vectors = {r.id: _ngram(_text(r, hide)) for r in rows}
        asked = _ngram(hide(question))
    else:
        vectors = {r.id: r.embedding_json for r in rows}
    q = norm(question)

    def rank(row: GlossaryTerm) -> tuple[bool, float]:
        return norm(row.term) not in q, -sum(a * b for a, b in zip(vectors[row.id], asked, strict=True))

    return sorted(rows, key=rank)[:top_k]


def save_term(db: Session, *, site_id: str, user_id: str, term: str, meaning: str, embedder: Embedder, hide: Callable[[str], str]) -> tuple[GlossaryTerm, str | None]:
    """추가하거나 같은 말의 뜻을 바꾼다. (저장한 용어, 바꾸기 전의 뜻)을 돌려준다."""
    key = norm(term)
    row = db.scalar(select(GlossaryTerm).where(GlossaryTerm.site_id == site_id, GlossaryTerm.term_key == key))
    before = row.meaning if row else None
    if row is None:
        row = GlossaryTerm(site_id=site_id, term=term.strip(), term_key=key, created_by=user_id)
        db.add(row)
    row.meaning, row.updated_at = meaning.strip(), utcnow()
    (row.embedding_json,) = embedder.embed([_text(row, hide)])
    row.embedding_model = embedder.name
    gap = _gap(db, site_id, key)
    if gap:
        gap.status = "ADDED"
    db.flush()
    return row, before


def _gap(db: Session, site_id: str, key: str) -> GlossaryGap | None:
    return db.scalar(select(GlossaryGap).where(GlossaryGap.site_id == site_id, GlossaryGap.term_key == key))


def drop_date_words(plan: dict, words: str) -> None:
    """날짜는 서버가 따로 읽는다. LLM이 모르는 말이라고 해도 사전을 묻지 않는다."""
    reported = plan.get("unknown_terms")
    if isinstance(reported, list):
        plan["unknown_terms"] = [t for t in reported if not (isinstance(t, str) and (norm(t) in norm(words) or _DATE.fullmatch(norm(t))))]


def record_unknown(db: Session, site_id: str, question: str, reported: object) -> list[str]:
    """LLM이 모른다고 한 말 중 정말 질문에 있는 말만 남긴다. '사전에 넣을 말이 아님'으로 표시한 말은 뺀다."""
    if not isinstance(reported, list):
        return []
    q, out = norm(question), []
    for term in reported:
        key = norm(term) if isinstance(term, str) else ""
        if not key or len(key) > 60 or key not in q or key in map(norm, out) or _DATE.fullmatch(key):
            continue
        gap = _gap(db, site_id, key)
        if gap is None:
            gap = GlossaryGap(site_id=site_id, term=term.strip(), term_key=key, asked_count=0)
            db.add(gap)
        elif gap.status == "DISMISSED":
            continue
        gap.status, gap.question, gap.asked_count, gap.last_asked_at = "OPEN", question[:500], gap.asked_count + 1, utcnow()
        out.append(term.strip())
    db.flush()
    return out
