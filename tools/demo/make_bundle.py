"""data/scenes/gen-01-ais의 사진으로 화면 시연 묶음(5분 간격 24장)을 runs/bundles/gen-01-story2/에 만든다.

저장소 폴더에서: uv run python tools/demo/make_bundle.py
사진은 바이트 그대로 복사하고, 파일 이름을 촬영 시각(YYYYMMDD_HHMMSS.jpg)으로 붙인다.
사진은 git에 없다. 저장소 주인에게 따로 받아 data/scenes/gen-01-ais/에 둔다.
"""
import datetime as dt
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCENE = ROOT / "data" / "scenes" / "gen-01-ais"
OUT = ROOT / "runs" / "bundles" / "gen-01-story2"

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

OUT.mkdir(parents=True, exist_ok=True)
t = dt.datetime(2026, 12, 21, 9, 0)
for name, count in STORY:
    for _ in range(count):
        shutil.copyfile(SCENE / f"{name}.jpg", OUT / t.strftime("%Y%m%d_%H%M%S.jpg"))
        t += dt.timedelta(minutes=5)
print(f"{OUT.relative_to(ROOT).as_posix()}: 사진 {sum(n for _, n in STORY)}장")
