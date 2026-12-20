"""생성 이미지 전후 쌍의 화소 차이를 잰다 (docs/generation.md의 '첫 시험 > 재는 것').

정의는 첫 시험과 같다.
- 차이: 0–255 단위, 세 색 채널 중 가장 큰 차이 (알파 채널은 뺀다)
- 바뀐 영역: 차이가 30 넘는 화소를 5×5 열기로 잡티를 지운 것
- 바뀐 곳 밖: 바뀐 영역을 감싼 상자를 사방 60화소 넓힌 상자의 바깥

쓰는 법 (저장소 폴더에서):
    uv run python -m zonecheck.evalkit.gendiff data/scenes/gen-01-ais
    uv run python -m zonecheck.evalkit.gendiff data/scenes/gen-01-ais --pair before.jpg after-01.jpg
    uv run python -m zonecheck.evalkit.gendiff data/scenes/gen-01-ais --heatmap runs/gendiff

장면 폴더만 주면 parent 파일이 같은 폴더에 있는 모든 after-*를 잰다. parent는
파일 이름에서 읽는다(after-01-08 → after-01, after-05 → before).
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

CHANGE_THRESHOLD = 30  # 바뀐 영역으로 보는 차이 (첫 시험의 정의)
BOX_PAD = 60  # 바뀐 영역 상자를 넓히는 화소 수 (첫 시험의 정의)
OPEN_KERNEL = 5  # 바뀐 영역의 잡티를 지우는 열기 크기 (첫 시험의 정의)
SMALL_THRESHOLD = 3  # '3 넘게 바뀐 화소' 비율에 쓰는 문턱

IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")


def read_image(path: Path) -> np.ndarray:
    """한글 경로에서도 읽히도록 np.fromfile과 cv2.imdecode를 쓴다."""
    image = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise ValueError(f"사진을 읽지 못했다: {path}")
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    return image


@dataclass
class PairResult:
    before: str
    after: str
    before_size: tuple[int, int]
    after_size: tuple[int, int]
    changed_box: tuple[int, int, int, int] | None = None  # x0, y0, x1, y1 (끝 포함)
    outside_mean: float | None = None
    outside_p99: float | None = None
    outside_max: int | None = None
    over_small_pct: float | None = None  # 화면 전체에서 3 넘게 바뀐 화소의 비율
    changed_pct: float | None = None  # 화면 전체에서 바뀐 영역(30 초과, 열기 뒤)의 비율

    @property
    def same_size(self) -> bool:
        return self.before_size == self.after_size


def channel_max_diff(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.abs(a[..., :3].astype(np.int16) - b[..., :3].astype(np.int16)).max(axis=2)


def measure(before_path: Path, after_path: Path, heatmap_dir: Path | None = None) -> PairResult:
    before = read_image(before_path)
    after = read_image(after_path)
    result = PairResult(
        before=before_path.name,
        after=after_path.name,
        before_size=(before.shape[1], before.shape[0]),
        after_size=(after.shape[1], after.shape[0]),
    )
    if not result.same_size:
        return result

    diff = channel_max_diff(before, after)
    height, width = diff.shape
    result.over_small_pct = float((diff > SMALL_THRESHOLD).mean() * 100)

    changed = (diff > CHANGE_THRESHOLD).astype(np.uint8)
    changed = cv2.morphologyEx(changed, cv2.MORPH_OPEN, np.ones((OPEN_KERNEL, OPEN_KERNEL), np.uint8))
    result.changed_pct = float(changed.mean() * 100)
    ys, xs = np.nonzero(changed)

    outside = np.ones_like(diff, bool)
    if len(xs):
        x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
        result.changed_box = (x0, y0, x1, y1)
        # 첫 시험의 슬라이스와 같게 둔다(끝 쪽은 pad 화소, 시작 쪽은 pad 화소 넓힘)
        outside[max(0, y0 - BOX_PAD) : y1 + BOX_PAD, max(0, x0 - BOX_PAD) : x1 + BOX_PAD] = False
    values = diff[outside]
    if values.size:
        result.outside_mean = float(values.mean())
        result.outside_p99 = float(np.percentile(values, 99))
        result.outside_max = int(values.max())

    if heatmap_dir is not None:
        heatmap_dir.mkdir(parents=True, exist_ok=True)
        heat = np.clip(diff * 4, 0, 255).astype(np.uint8)
        vis = cv2.applyColorMap(heat, cv2.COLORMAP_INFERNO)
        if result.changed_box:
            x0, y0, x1, y1 = result.changed_box
            cv2.rectangle(
                vis,
                (max(0, x0 - BOX_PAD), max(0, y0 - BOX_PAD)),
                (min(width - 1, x1 + BOX_PAD), min(height - 1, y1 + BOX_PAD)),
                (255, 255, 0),
                4,
            )
        vis = cv2.resize(vis, (width // 2, height // 2), interpolation=cv2.INTER_AREA)
        name = f"{before_path.parent.name}_{before_path.stem}_to_{after_path.stem}.png"
        cv2.imencode(".png", vis)[1].tofile(str(heatmap_dir / name))
    return result


AFTER_PATTERN = re.compile(r"^after-(?P<chain>[0-9a-z]+(?:-[0-9a-z]+)*)$")


def parent_stem(after_stem: str) -> str | None:
    """after-01-08 → after-01, after-05b → before. 편집 사진이 아니면 None."""
    match = AFTER_PATTERN.match(after_stem)
    if not match:
        return None
    steps = match.group("chain").split("-")
    return "before" if len(steps) == 1 else "after-" + "-".join(steps[:-1])


def find_by_stem(folder: Path, stem: str) -> Path | None:
    for path in sorted(folder.iterdir()):
        if path.stem == stem and path.suffix.lower() in IMAGE_SUFFIXES:
            return path
    return None


def scene_pairs(folder: Path) -> list[tuple[Path, Path]]:
    pairs = []
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        parent = parent_stem(path.stem)
        if parent is None:
            continue
        parent_path = find_by_stem(folder, parent)
        if parent_path is None:
            print(f"원본을 찾지 못해 건너뜀: {path.name} (찾은 이름: {parent}.*)", file=sys.stderr)
            continue
        pairs.append((parent_path, path))
    return pairs


def format_row(r: PairResult) -> str:
    size = "같음" if r.same_size else f"다름 {r.before_size}→{r.after_size}"
    if not r.same_size:
        return f"{r.before} → {r.after} | {size}"
    if r.outside_mean is None:
        outside = "바뀐 곳 밖이 없음"
    else:
        outside = f"{r.outside_mean:.1f} / {r.outside_p99:.0f} / {r.outside_max}"
    box = "없음" if r.changed_box is None else "x{}–{} y{}–{}".format(r.changed_box[0], r.changed_box[2], r.changed_box[1], r.changed_box[3])
    return (
        f"{r.before} → {r.after} | 크기 {size} | 밖 평균/99%/최대 {outside} | "
        f"3 초과 {r.over_small_pct:.1f}% | 바뀐 영역 {r.changed_pct:.2f}% 상자 {box}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="생성 이미지 전후 쌍의 화소 차이를 잰다")
    parser.add_argument("scene", type=Path, help="장면 폴더 (data/scenes/gen-01-ais 등)")
    parser.add_argument("--pair", nargs=2, metavar=("BEFORE", "AFTER"), help="장면 폴더 안의 두 파일만 잰다")
    parser.add_argument("--heatmap", type=Path, help="차이 지도를 저장할 폴더 (git에 넣지 않는 runs/ 아래를 권한다)")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if args.pair:
        pairs = [(args.scene / args.pair[0], args.scene / args.pair[1])]
    else:
        pairs = scene_pairs(args.scene)
    if not pairs:
        print("잴 쌍이 없다", file=sys.stderr)
        return 1
    for before_path, after_path in pairs:
        print(format_row(measure(before_path, after_path, args.heatmap)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
