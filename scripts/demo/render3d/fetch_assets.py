#!/usr/bin/env python3
"""3D 평가 영상에 쓰는 자료를 내려받는다 (약 500MB). 이미 받은 파일은 건너뛴다.

  python scripts/demo/render3d/fetch_assets.py <자료 폴더>
  python scripts/demo/render3d/fetch_assets.py <자료 폴더> --synth   # 합성 사진용. 작업자는 받지 않는다

- Poly Haven (CC0): 물건과 벽·바닥 질감. https://polyhaven.com/license
- Microsoft Rocketbox (MIT): 작업자와 동작. https://github.com/microsoft/Microsoft-Rocketbox
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import concurrent.futures
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

MODELS = (
    "korean_fire_extinguisher_01 plastic_jerrycan cardboard_box_01 wooden_crate_01 wooden_crate_02 steel_frame_shelves_03 rollershutter_door "
    "power_box_01 plastic_crate_01 barrel_03 ladder_sectioned_01 industrial_pastic_container tool_cart"
).split()
TEXTURES = "concrete_floor_worn_001 painted_plaster_wall corrugated_iron_02".split()
# 합성 사진(scripts/dataset/synth)에만 더 쓰는 것
SYNTH_MODELS = "metal_jerrycan hand_truck industrial_storage_cart".split()
SYNTH_TEXTURES = (
    "concrete_floor_02 concrete_floor_painted painted_concrete garage_floor hangar_concrete_floor smooth_concrete_floor "
    "concrete_block_wall worn_plaster_wall white_plaster_02"
).split()
ROCKETBOX = "https://github.com/microsoft/Microsoft-Rocketbox.git"
ROCKETBOX_COMMIT = "0943055db6ec570bcef9f2c8b41c9e5467c808f9"
AVATARS = ("Construction_Male_01", "Construction_Male_03", "Delivery_Male_01")
MOTIONS = (
    "all_animations_max_motextr_xy/m_walk_neutral_01", "all_animations_max_motextr_static/m_idle_neutral_01",
    "all_animations_max_motextr_static/m_idle_look_around_01", "all_animations_max_motextr_xy/m_crouch_in", "all_animations_max_motextr_xy/m_crouch_out",
)


def get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 render-script"}), timeout=120) as r:
        return r.read()


def save(path: Path, url: str) -> None:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(get(url))


def model(root: Path, name: str) -> None:
    main = json.loads(get(f"https://api.polyhaven.com/files/{name}"))["gltf"]["1k"]["gltf"]
    save(root / name / f"{name}.gltf", main["url"])
    for rel, item in main["include"].items():
        target = (root / name / rel).resolve()
        if not target.is_relative_to(root.resolve()):
            raise ValueError(f"{name}: 폴더 밖을 가리키는 파일 이름 {rel}")
        save(target, item["url"])


def texture(root: Path, name: str) -> None:
    files = json.loads(get(f"https://api.polyhaven.com/files/{name}"))
    for kind, short in (("Diffuse", "diff"), ("Rough", "rough"), ("nor_gl", "nor")):
        save(root / name / f"{short}.jpg", files[kind]["2k"]["jpg"]["url"])


def rocketbox(folder: Path) -> None:
    """저장소 전체(수 GB) 대신 쓰는 파일만 받는다."""
    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(folder), *args], check=True)

    if not (folder / ".git").is_dir():
        subprocess.run(["git", "clone", "--filter=blob:none", "--no-checkout", "--depth", "1", ROCKETBOX, str(folder)], check=True)
        git("fetch", "--depth", "1", "--filter=blob:none", "origin", ROCKETBOX_COMMIT)
    people = [f"Assets/Avatars/Professions/{a}/{sub}" for a in AVATARS for sub in ("Export", "Textures")]
    git("checkout", ROCKETBOX_COMMIT, "--", *people, *(f"Assets/Animations/{m}.max.fbx" for m in MOTIONS))


def main() -> int:
    synth = sys.argv[2:] == ["--synth"]
    if len(sys.argv) != 2 and not synth:
        print(__doc__)
        return 2
    root = Path(sys.argv[1])
    (root / "ph").mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        jobs = [pool.submit(model, root / "ph", m) for m in MODELS + SYNTH_MODELS * synth] + [pool.submit(texture, root / "ph", t) for t in TEXTURES + SYNTH_TEXTURES * synth]
        for j in jobs:
            j.result()
    if not synth:
        rocketbox(root / "rb")
    print(f"자료를 {root}에 받았습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
