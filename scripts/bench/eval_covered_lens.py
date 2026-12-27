"""렌즈가 일부만 가려진 사진을 "볼 수 없음"으로 거르는지 잰다 (통합 명세 B4, 이슈 105).

멀쩡한 사진 폴더를 주면 두 가지를 센다.
- 멀쩡한 사진을 잘못 거른 비율
- 같은 사진의 일부를 흐린 물건으로 덮거나 온통 뿌옇게 만든 사진을 거른 비율. 가림은 계산으로 만든 것이다

    python scripts/bench/eval_covered_lens.py 사진폴더 [사진폴더 ...]
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

from __future__ import annotations

import argparse
import io
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

SHARES = (0.5, 0.7, 0.85, 0.95)
SKINS = ((150, 105, 85), (60, 55, 55), (190, 190, 185))  # 손, 어두운 천, 밝은 테이프


def _small(photo: Image.Image) -> Image.Image:
    return photo.convert("RGB").resize((640, max(64, round(640 * photo.height / photo.width))))


def cover(photo: Image.Image, share: float, rng: random.Random) -> Image.Image:
    """렌즈 바로 앞의 물건이 한쪽에서 share만큼 덮은 화면. 초점이 맞지 않아 경계가 흐리다."""
    img = _small(photo)
    w, h = img.size
    box = rng.choice([(0, 0, w * share, h), (w * (1 - share), 0, w, h), (0, 0, w, h * share), (0, h * (1 - share), w, h)])
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rectangle(box, fill=255)
    noise = np.random.default_rng(rng.randrange(1 << 30)).normal(0, 2, (h, w, 3))
    thing = np.array(rng.choice(SKINS)) * np.linspace(0.7, 1.3, w)[None, :, None] + noise
    return Image.composite(Image.fromarray(thing.clip(0, 255).astype("uint8")), img, mask.filter(ImageFilter.GaussianBlur(rng.choice([8, 14, 25, 40]))))


def haze(photo: Image.Image, rng: random.Random) -> Image.Image:
    """온통 뿌옇고 한쪽에서 빛이 들어온 화면. 2026-12-26 핸드폰 시험에서 놓친 사진의 모습이다."""
    img = _small(photo)
    w, h = img.size
    a = np.asarray(img.filter(ImageFilter.GaussianBlur(rng.choice([15, 25, 40]))), dtype=np.float32) * 0.4 + 60
    side = np.linspace(0, 1, w)[None, :, None]
    side = side if rng.random() < 0.5 else side[:, ::-1]
    lit = np.linspace(0, 1, h)[:, None, None] > rng.uniform(0.2, 0.6)
    a = a + np.clip((side - 0.75) * 4, 0, 1) * 180 * lit + np.random.default_rng(rng.randrange(1 << 30)).normal(0, 4, a.shape)
    return Image.fromarray(a.clip(0, 255).astype("uint8"))


def _jpeg(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def measure(paths: list[Path], sample: int, seed: int) -> dict[str, tuple[int, int]]:
    """이름 -> (볼 수 없다고 한 장수, 전체)"""
    from app.services.change_gate import is_usable_photo

    rng = random.Random(seed)
    result = {"멀쩡한 사진": (sum(not is_usable_photo(p.read_bytes()) for p in paths), len(paths))}
    picked = [Image.open(p) for p in rng.sample(paths, min(sample, len(paths)))]
    for name, make in [("온통 뿌옇고 한쪽에 빛", haze)] + [(f"{s:.0%} 가림", lambda p, r, s=s: cover(p, s, r)) for s in SHARES]:
        result[name] = (sum(not is_usable_photo(_jpeg(make(p, rng))) for p in picked), len(picked))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folders", type=Path, nargs="+")
    parser.add_argument("--sample", type=int, default=150, help="가린 사진을 만들 장수")
    parser.add_argument("--seed", type=int, default=0)
    a = parser.parse_args()
    paths = sorted(p for f in a.folders for p in f.rglob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    if not paths:
        parser.error("사진이 없습니다.")
    for name, (hit, total) in measure(paths, a.sample, a.seed).items():
        print(f"{name}: 볼 수 없음 {hit}/{total} ({hit / total:.1%})")


if __name__ == "__main__":
    main()
