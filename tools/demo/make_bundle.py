"""data/scenes/gen-01-ais의 사진으로 화면 시연 묶음 둘(5분 간격)을 runs/bundles/에 만든다.

- gen-01-story2: 24장. 질문 1–3만 본다.
- gen-01-story3: 32장. 뒤에 다른 물건과 통 둘 장면을 잇는다. 저장된 탐지 결과가 있으면 detections.json을 함께 넣는다.
  서버의 --detections에 이 파일을 주면 질문 4·5도 본다.

저장소 폴더에서: uv run python tools/demo/make_bundle.py
사진은 바이트 그대로 복사하고, 파일 이름을 촬영 시각(YYYYMMDD_HHMMSS.jpg)으로 붙인다.
사진은 git에 없다. 저장소 주인에게 따로 받아 data/scenes/gen-01-ais/에 둔다.
"""
import datetime as dt
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from zonecheck.judge.detect import DETECTIONS_FORMAT, photo_key  # noqa: E402
from zonecheck.service.ingest import load_image  # noqa: E402

SCENE = ROOT / "data" / "scenes" / "gen-01-ais"
BUNDLES = ROOT / "runs" / "bundles"
MODEL = "grounding-dino-tiny"  # 장면 폴더의 pred.<모델>*.json을 읽는다

# (사진, 장수). 기준 → 통로에 상자 → 가운데 통 빠짐 → 기준 → 대차가 통로로 감 → 키 큰 더미가 대차 칸을 가림 → 기준
STORY = [
    ("before", 2),
    ("after-01", 7),
    ("after-08", 3),
    ("before", 2),
    ("after-05", 5),
    ("after-13", 3),
    ("before", 2),
]
# 대차 자리에 상자(다른 물건) → 기준 → 앞쪽 칸에 통 둘(수량 다름)
ITEMS = [("after-10", 3), ("before", 2), ("after-09", 3)]


def write_photos(out: Path, story: list[tuple[str, int]]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    t = dt.datetime(2026, 12, 21, 9, 0)
    for name, count in story:
        for _ in range(count):
            shutil.copyfile(SCENE / f"{name}.jpg", out / t.strftime("%Y%m%d_%H%M%S.jpg"))
            t += dt.timedelta(minutes=5)
    print(f"{out.relative_to(ROOT).as_posix()}: 사진 {sum(n for _, n in story)}장")


def write_detections(out: Path, names: set[str]) -> None:
    preds = sorted(SCENE.glob(f"pred.{MODEL}*.json"))
    if not preds:
        print("저장된 탐지 결과가 없어 detections.json은 만들지 않았다. 질문 1–3만 볼 수 있다")
        return
    images = json.loads(preds[0].read_text(encoding="utf-8"))["images"]
    photos = {}
    for name in sorted(names):
        image, _, reason = load_image(SCENE / f"{name}.jpg")
        if image is None:
            raise SystemExit(f"{name}.jpg: {reason}")
        photos[photo_key(image)] = {"source": f"{name}.jpg", "boxes": images[f"{name}.jpg"]["boxes"]}
    data = {"format": DETECTIONS_FORMAT, "model": MODEL, "photos": photos}
    path = out / "detections.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{path.relative_to(ROOT).as_posix()}: 저장된 탐지 결과 {len(photos)}장")


write_photos(BUNDLES / "gen-01-story2", STORY)
write_photos(BUNDLES / "gen-01-story3", STORY + ITEMS)
write_detections(BUNDLES / "gen-01-story3", {n for n, _ in STORY + ITEMS})
