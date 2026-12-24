"""Kaggle에서 도는 학습 코드. pack_for_kaggle.py로 만든 데이터셋을 붙여서 쓴다.

세션이 끊기기 전에 스스로 멈추고 /kaggle/working/run/resume.pt를 남긴다.
이어서 하려면 이 커널의 출력을 입력(kernel_sources)으로 붙이고 다시 실행한다. resume.pt가 있으면 이어서 학습한다.
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

INPUT = Path(os.environ.get("KAGGLE_INPUT", "/kaggle/input"))
WORK = Path(os.environ.get("KAGGLE_WORK", "/kaggle/working"))
DATA = Path(os.environ.get("KAGGLE_DATA", "/tmp/data"))
MAX_HOURS = os.environ.get("MAX_HOURS", "11")  # 세션 한도 12시간보다 짧게. 처음에는 "0.5"로 바꿔 시험한다

pack = next(INPUT.rglob("pack.json"), None)
if pack is None:
    sys.exit("pack.json이 없습니다. 데이터셋을 이 노트북에 붙였는지 확인하세요.")
src = pack.parent
for name in ("train", "val", "code"):
    if (DATA / name).exists():
        continue
    if (src / name).is_dir():
        shutil.copytree(src / name, DATA / name)  # 입력 폴더는 읽기 전용이라 라벨 캐시를 못 쓴다
        continue
    # 올린 방식에 따라 압축 파일로 남아 있기도 하다. 안에 최상위 폴더가 있을 수도, 없을 수도 있다
    archive = next(p for p in (src / f"{name}.zip", src / f"{name}.tar") if p.is_file())
    unpacked = DATA / f"_{name}"
    shutil.unpack_archive(archive, unpacked)
    inner = unpacked / name
    shutil.move(inner if inner.is_dir() else unpacked, DATA / name)

DATA.mkdir(parents=True, exist_ok=True)
yaml = DATA / "dataset.yaml"
yaml.write_text(f"path: {DATA}\n" + json.loads(pack.read_text(encoding="utf-8"))["classes_yaml"], encoding="utf-8")

if not os.environ.get("SKIP_INSTALL"):
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "ultralytics==8.4.253"], check=True)

cmd = [
    sys.executable, str(DATA / "code" / "train_yolo.py"),
    "--config", str(DATA / "code" / "baseline_6class.yaml"),
    "--data", str(yaml), "--output-dir", str(WORK / "run"),
    "--max-hours", MAX_HOURS, "--device", os.environ.get("TRAIN_DEVICE", "0"),
    "--skip-split-check",  # 분할 검사는 묶기 전에 우리 PC에서 끝낸다. 여기에는 검사에 필요한 원본이 없다
]
previous = next(INPUT.rglob("resume.pt"), None)
if previous:
    # 이전 최고 모델과 기록을 가져온다. 남은 에폭에서 더 좋아지지 않으면 이전 best.pt가 결과다
    shutil.copytree(previous.parent, WORK / "run", dirs_exist_ok=True)
    cmd += ["--resume", str(previous)]
raise SystemExit(subprocess.run(cmd).returncode)
