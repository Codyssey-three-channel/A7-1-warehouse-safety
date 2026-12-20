"""평가 자료의 모양: 장면, 사진, 구역별 정답 사실. 폴더에서 읽고 폴더로 쓴다.

정답은 기준이 아니라 관측 사실로 단다(D-09의 5번). 사진·구역마다 "물건의 바닥면이 구역과 얼마나
겹쳤는가, 선을 넘었는가, 화면에서만 가리는 물건이 있는가, 얼마나 가려졌는가"를 적고, 기대하는 값(Value)은
`expected_value()`가 기준(`TruthCriteria`)을 받아 그때 계산한다. 기준을 바꿔도 정답을 다시 달지 않는다.

폴더 형식 (합성 장면, 생성 이미지 전후 쌍, 손으로 단 정답이 모두 같은 모양이다)::

    <장면 폴더>/
      scene.json
      before.png          기준 사진 (여러 장 가능)
      after-01.png        점검 사진

scene.json 예시. 꼭 필요한 것은 zones, references, photos[].file, photos[].truth[구역].objects[].inside_ratio 이다::

    {
      "format": "zonecheck-scene/1",
      "scene_id": "gen-trial-01",
      "source": "generated",
      "zones": [
        {"id": "aisle", "name": "통로", "kind": "keep_clear", "importance": "normal",
         "polygon": [[120, 500], [420, 500], [380, 200], [200, 200]]},
        {"id": "seat", "name": "대차 자리", "kind": "home", "importance": "normal",
         "polygon": [[600, 480], [820, 480], [780, 300], [620, 300]],
         "expected": {"item": "cart", "min_count": 1, "max_count": 1}}
      ],
      "references": ["before.png"],
      "photos": [
        {"file": "after-01.png", "captured_at": "2026-01-05T09:05:00", "tags": ["생성 이미지"],
         "truth": {
           "aisle": {"objects": [{"item": "box", "inside_ratio": 1.0}]},
           "seat": {"objects": [{"item": "cart", "inside_ratio": 0.8, "crosses_line": true}],
                    "screen_only_cover": 0.0, "unseen": false}
         }}
      ]
    }

- kind는 keep_clear(비워 둘 곳) 또는 home(지정석), importance는 high 또는 normal.
- check_interval_s, grace_s를 빼면 `ZONE_DEFAULTS`의 초기값을 쓴다.
- captured_at을 빼면 2026-01-05 09:00부터 5분 간격으로 채운다.
- 정답에 적지 않은 구역은 "그 구역에 관련된 물건이 없다"로 읽는다.
- 손으로 다는 정답은 inside_ratio(물건 바닥면 중 구역 안 비율)와 crosses_line(선에 걸침)만 적어도 된다.
  사람이 봐도 가를 수 없으면 "unseen": true를 적는다.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timedelta
from pathlib import Path
from typing import Sequence

import cv2
import numpy as np

from zonecheck.core.config import ZONE_DEFAULTS
from zonecheck.core.types import Expected, Importance, Value, Zone, ZoneKind

FORMAT = "zonecheck-scene/1"
_DEFAULT_START = datetime(2026, 1, 5, 9, 0)


# ---------------------------------------------------------------- 정답 사실


@dataclass(frozen=True)
class ObjectFact:
    """구역 하나에서 본 물건 하나의 사실. 모르는 값은 None으로 둔다."""

    item: str = "box"  # 종류 (등록한 물건이면 Expected.item과 같은 이름)
    inside_ratio: float = 0.0  # 물건 바닥면 중 구역 안에 든 비율
    zone_ratio: float | None = None  # 구역 넓이 중 물건 바닥면이 덮은 비율
    intrusion_m: float | None = None  # 바닥면이 선 안쪽으로 들어온 깊이(m)
    outside_m: float | None = None  # 바닥면이 선 바깥으로 나간 거리(m)
    gap_m: float | None = None  # 바닥면이 구역 밖일 때 선까지의 거리(m)
    crosses_line: bool | None = None  # 바닥면이 선의 안과 밖에 모두 있다
    screen_cover: float | None = None  # 화면에서 이 물건이 구역을 가린 비율
    visible_ratio: float | None = None  # 화면에서 이 물건이 보이는 비율 (앞 물건에 가리지 않은 부분)
    height_m: float | None = None
    color: str | None = None
    floor_like: bool = False  # 바닥과 비슷한 색
    role: str = ""  # 합성 장면에서 놓은 목적

    @property
    def on_floor(self) -> bool:
        """바닥면이 구역과 겹쳤는가."""
        return self.inside_ratio > 0

    def to_dict(self) -> dict:
        d = asdict(self)
        return {k: v for k, v in d.items() if v is not None and v != "" and not (k == "floor_like" and v is False)}

    @classmethod
    def from_dict(cls, d: dict) -> ObjectFact:
        names = {f.name for f in fields(cls)}
        unknown = set(d) - names
        if unknown:
            raise ValueError(f"모르는 물건 항목: {sorted(unknown)}")
        return cls(**d)


@dataclass(frozen=True)
class ZoneTruth:
    """사진 한 장에서 구역 하나의 정답 사실."""

    zone_id: str
    objects: tuple[ObjectFact, ...] = ()  # 구역과 바닥이 겹쳤거나, 화면에서 가렸거나, 가까이 있는 물건
    screen_only_cover: float = 0.0  # 바닥이 구역 밖인 물건이 화면에서 구역을 가린 비율
    occluded_ratio: float = 0.0  # 모든 물건이 화면에서 구역을 가린 비율
    unseen: bool = False  # 사람이 봐도 가를 수 없다 (손으로 다는 정답에서 쓴다)
    tags: tuple[str, ...] = ()  # 이 구역에서 일어난 변화의 종류

    @property
    def floor_occupied(self) -> bool:
        """바닥면이 구역과 겹친 물건이 있는가."""
        return any(o.on_floor for o in self.objects)

    @property
    def screen_only(self) -> bool:
        """바닥은 밖인데 화면에서 구역을 가리는 물건이 있는가."""
        return any(not o.on_floor and (o.screen_cover or 0) > 0 for o in self.objects)

    def to_dict(self) -> dict:
        d: dict = {"objects": [o.to_dict() for o in self.objects]}
        if self.screen_only_cover:
            d["screen_only_cover"] = self.screen_only_cover
        if self.occluded_ratio:
            d["occluded_ratio"] = self.occluded_ratio
        if self.unseen:
            d["unseen"] = True
        if self.tags:
            d["tags"] = list(self.tags)
        return d

    @classmethod
    def from_dict(cls, zone_id: str, d: dict) -> ZoneTruth:
        return cls(
            zone_id=zone_id,
            objects=tuple(ObjectFact.from_dict(o) for o in d.get("objects", ())),
            screen_only_cover=float(d.get("screen_only_cover", 0.0)),
            occluded_ratio=float(d.get("occluded_ratio", 0.0)),
            unseen=bool(d.get("unseen", False)),
            tags=tuple(d.get("tags", ())),
        )


# ---------------------------------------------------------------- 사실에서 기대하는 값


@dataclass(frozen=True)
class TruthCriteria:
    """정답 사실에서 기대하는 값을 계산하는 기준. 모두 AI 초기값이고 확인한 적이 없다.

    margin_m: 선을 이만큼 넘어야 '들어옴'·'넘음'으로 본다. 테이프 폭(5cm). ref: D-09의 결정 3번
    band_m: margin_m ± band_m 안은 사람도 가르기 어려워 채점에서 뺀다(정답 None).
    seat_min_inside: 바닥면의 이 비율 이상이 지정석 안이면 '자리에 있음'으로 본다.
    min_visible: 물건이 화면에서 이 비율 미만만 보이면 사람도 못 본다고 본다.
    unseen_cover: 바닥이 밖인 물건이 구역을 이 비율 이상 가리면 비었는지 가를 수 없다고 본다.
    """

    margin_m: float = 0.05
    band_m: float = 0.02
    seat_min_inside: float = 0.5
    min_visible: float = 0.25
    unseen_cover: float = 0.5


_AMBIGUOUS = object()


def _past_margin(depth: float | None, fallback: bool, c: TruthCriteria):
    """깊이가 마진을 넘었는가. 경계 띠 안이면 _AMBIGUOUS, 깊이를 모르면 fallback."""
    if depth is None:
        return fallback
    if abs(depth - c.margin_m) <= c.band_m:
        return _AMBIGUOUS
    return depth > c.margin_m


def _visible(o: ObjectFact, c: TruthCriteria) -> bool:
    return o.visible_ratio is None or o.visible_ratio >= c.min_visible


def expected_value(zone: Zone, truth: ZoneTruth, criteria: TruthCriteria | None = None) -> Value | None:
    """정답 사실에서 이 사진·구역에 기대하는 값. None은 '애매해서 채점에서 뺌'이다.

    비워 둘 곳: 바닥면이 마진보다 깊이 들어온 물건이 보이면 '물건 있음'. ref: D-09의 결정 1·2번
    지정석: 등록한 물건이 자리에 없으면 '자리 비움', 있는데 마진보다 밖으로 나갔으면 '선 걸침'.
    둘 다 바닥이 밖인 물건이 구역을 많이 가렸거나 물건이 가려 안 보이면 '볼 수 없음'.
    """
    c = criteria or TruthCriteria()
    if truth.unseen:
        return Value.UNSEEN
    if zone.kind is ZoneKind.KEEP_CLEAR:
        return _keep_clear_value(truth, c)
    return _home_value(zone, truth, c)


def _keep_clear_value(truth: ZoneTruth, c: TruthCriteria) -> Value | None:
    inside, ambiguous = [], False
    for o in truth.objects:
        r = _past_margin(o.intrusion_m, o.on_floor, c) if o.on_floor else False
        if r is _AMBIGUOUS:
            ambiguous = True
        elif r:
            inside.append(o)
    if inside:
        return Value.OBJECT_PRESENT if any(_visible(o, c) for o in inside) else Value.UNSEEN
    if ambiguous:
        return None
    if truth.screen_only_cover >= c.unseen_cover:
        return Value.UNSEEN
    return Value.NORMAL


def _home_value(zone: Zone, truth: ZoneTruth, c: TruthCriteria) -> Value | None:
    exp = zone.expected
    seated = [o for o in truth.objects if o.inside_ratio >= c.seat_min_inside]
    partial = [o for o in truth.objects if 0 < o.inside_ratio < c.seat_min_inside]
    if seated and not all(_visible(o, c) for o in seated):
        return Value.UNSEEN
    matching = [o for o in seated if exp is None or o.item == exp.item]
    others = [o for o in seated if o not in matching]
    if not matching:
        if partial:
            return None  # 자리에 반쯤 걸친 물건: 비었는지 가르기 어렵다
        if others:
            return Value.WRONG_ITEM
        if truth.screen_only_cover >= c.unseen_cover:
            return Value.UNSEEN
        return Value.EMPTY_HOME
    n = len(matching)
    if exp is not None and ((exp.min_count is not None and n < exp.min_count) or (exp.max_count is not None and n > exp.max_count)):
        return Value.COUNT_MISMATCH
    over = [_past_margin(o.outside_m, bool(o.crosses_line), c) for o in matching]
    if any(r is True for r in over):
        return Value.OVER_LINE
    if any(r is _AMBIGUOUS for r in over):
        return None
    return Value.NORMAL


# ---------------------------------------------------------------- 장면과 사진


@dataclass
class Photo:
    """점검 사진 한 장과 구역별 정답 사실."""

    captured_at: datetime
    image: np.ndarray  # BGR uint8
    truth: dict[str, ZoneTruth]  # 구역 id → 정답 사실
    tags: tuple[str, ...] = ()  # 사진 전체의 조건 (조명, 흔들림 등)
    name: str = ""


@dataclass
class Scene:
    """고정 카메라 하나, 구역 여럿, 기준 사진, 점검 사진 여러 장."""

    scene_id: str
    zones: tuple[Zone, ...]
    references: list[np.ndarray]  # 빈 상태의 기준 사진. 지정석도 빈 바닥이 기준이다(D-08의 결정 3번)
    photos: list[Photo]
    source: str = "synthetic"  # synthetic(코드 합성) / generated(생성 이미지) / real(진짜 사진)
    meta: dict = field(default_factory=dict)

    @property
    def reference(self) -> np.ndarray:
        return self.references[0]

    def zone(self, zone_id: str) -> Zone:
        for z in self.zones:
            if z.id == zone_id:
                return z
        raise KeyError(zone_id)

    def expected(self, photo: Photo, zone_id: str, criteria: TruthCriteria | None = None) -> Value | None:
        """사진·구역의 기대 값. 정답에 없는 구역은 '관련된 물건 없음'으로 계산한다."""
        truth = photo.truth.get(zone_id) or ZoneTruth(zone_id)
        return expected_value(self.zone(zone_id), truth, criteria)


# ---------------------------------------------------------------- 폴더 읽기·쓰기


def _read_image(path: Path) -> np.ndarray:
    # cv2.imread는 한글 경로를 못 읽어 바이트로 읽고 푼다.
    data = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"사진을 읽지 못했다: {path}")
    return img


def _write_image(path: Path, image: np.ndarray) -> None:
    ok, buf = cv2.imencode(path.suffix or ".png", image)
    if not ok:
        raise ValueError(f"사진을 쓰지 못했다: {path}")
    buf.tofile(str(path))


def zone_to_dict(z: Zone) -> dict:
    d = {
        "id": z.id,
        "name": z.name,
        "kind": z.kind.value,
        "importance": z.importance.value,
        "polygon": [[float(x), float(y)] for x, y in z.polygon],
        "check_interval_s": z.check_interval.total_seconds(),
        "grace_s": z.grace.total_seconds(),
    }
    if z.expected is not None:
        d["expected"] = {k: v for k, v in asdict(z.expected).items() if v is not None}
    if z.baseline_occupied:
        d["baseline_occupied"] = True
    return d


def zone_from_dict(d: dict) -> Zone:
    kind = ZoneKind(d["kind"])
    importance = Importance(d.get("importance", "normal"))
    defaults = ZONE_DEFAULTS[(kind, importance)]
    exp = d.get("expected")
    return Zone(
        id=d["id"],
        name=d.get("name", d["id"]),
        kind=kind,
        importance=importance,
        polygon=tuple((float(x), float(y)) for x, y in d["polygon"]),
        check_interval=timedelta(seconds=d["check_interval_s"]) if "check_interval_s" in d else defaults.check_interval,
        grace=timedelta(seconds=d["grace_s"]) if "grace_s" in d else defaults.grace,
        expected=Expected(**exp) if exp else None,
        baseline_occupied=bool(d.get("baseline_occupied", False)),
    )


def save_scene(scene: Scene, folder: str | Path) -> Path:
    """장면을 폴더에 PNG와 scene.json으로 쓴다. 쓴 scene.json의 경로를 낸다."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    refs = []
    for i, img in enumerate(scene.references):
        name = "before.png" if len(scene.references) == 1 else f"before-{i + 1:02d}.png"
        _write_image(folder / name, img)
        refs.append(name)
    photos = []
    for i, p in enumerate(scene.photos):
        name = f"after-{i + 1:02d}.png"
        _write_image(folder / name, p.image)
        photos.append(
            {
                "file": name,
                "captured_at": p.captured_at.isoformat(),
                "tags": list(p.tags),
                "truth": {zid: t.to_dict() for zid, t in p.truth.items()},
            }
        )
    doc = {
        "format": FORMAT,
        "scene_id": scene.scene_id,
        "source": scene.source,
        "meta": scene.meta,
        "zones": [zone_to_dict(z) for z in scene.zones],
        "references": refs,
        "photos": photos,
    }
    path = folder / "scene.json"
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_scene(folder: str | Path) -> Scene:
    """폴더 하나(scene.json과 사진들)를 장면으로 읽는다. 형식은 이 파일 맨 위의 설명을 따른다."""
    folder = Path(folder)
    doc = json.loads((folder / "scene.json").read_text(encoding="utf-8"))
    fmt = doc.get("format", FORMAT)
    if fmt != FORMAT:
        raise ValueError(f"모르는 형식: {fmt}")
    zones = tuple(zone_from_dict(z) for z in doc["zones"])
    ids = {z.id for z in zones}
    refs = [_read_image(folder / name) for name in doc["references"]]
    if not refs:
        raise ValueError("기준 사진이 없다")
    shape = refs[0].shape
    photos = []
    for i, p in enumerate(doc["photos"]):
        img = _read_image(folder / p["file"])
        if img.shape != shape:
            raise ValueError(f"기준 사진과 크기가 다르다: {p['file']} {img.shape} != {shape}")
        truth = {}
        for zid, t in p.get("truth", {}).items():
            if zid not in ids:
                raise ValueError(f"정답에 모르는 구역: {zid}")
            truth[zid] = ZoneTruth.from_dict(zid, t)
        at = datetime.fromisoformat(p["captured_at"]) if "captured_at" in p else _DEFAULT_START + timedelta(minutes=5 * i)
        photos.append(Photo(captured_at=at, image=img, truth=truth, tags=tuple(p.get("tags", ())), name=p["file"]))
    return Scene(
        scene_id=doc.get("scene_id", folder.name),
        zones=zones,
        references=refs,
        photos=photos,
        source=doc.get("source", "generated"),
        meta=doc.get("meta", {}),
    )


def load_scenes(root: str | Path) -> list[Scene]:
    """root 아래에서 scene.json이 있는 폴더를 모두 장면으로 읽는다(이름 순)."""
    root = Path(root)
    return [load_scene(p.parent) for p in sorted(root.rglob("scene.json"))]


def total_photos(scenes: Sequence[Scene]) -> int:
    return sum(len(s.photos) for s in scenes)
