#!/usr/bin/env python3
"""무료 코랩에서 Qwen3.5-4B를 v7 자료로 학습한다 (docs/colab_training_guide.md).
구글 드라이브 노트북(qwen_v6.ipynb)은 정해 둔 커밋의 코드를 쓴다. GitHub 노트북(qwen_v7_github.ipynb)은 gh_train.py가 이 파일을 부른다.

  prepare  바탕 모델을 받고 학습 자료를 만든다. 만들 때 적어 둔 SHA-256(manifest.json)과 다르면 멈춘다
  try      30단계만 돌려 이 GPU에서 되는 설정을 고르고 걸리는 시간을 잰다
  train    끝까지 학습한다. 드라이브에 저장한 것이 있으면 거기서 이어서 한다
  pack     끝난 결과를 드라이브에 zip 하나로 묶는다

코랩이 끊기면 컴퓨터의 파일이 모두 사라진다. 그래서 이어서 할 파일을 구글 드라이브의 두 자리(a, b)에 번갈아 적는다.
적는 도중에 끊겨도 다른 자리의 것이 남는다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
DATA, RUNS = ROOT / "data/processed/llm_qwen_v7", ROOT / "runs"
RUN = ROOT / "scripts/training/qwen/run_qwen.py"
SAVE_EVERY = 40 * 60  # 초. 드라이브가 옛 파일을 휴지통이나 버전으로 남길 수 있어 자주 적지 않는다


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def copy_over(source: Path, target: Path) -> str:
    """있는 파일 위에 덮어쓴다. 새 파일로 바꿔치기하면 드라이브의 휴지통에 옛 파일이 쌓인다. 적은 내용의 SHA-256을 돌려준다."""
    target.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with source.open("rb") as r, target.open("wb") as w:
        while block := r.read(1 << 22):
            digest.update(block)
            w.write(block)
        w.flush()
        os.fsync(w.fileno())
    return digest.hexdigest()


class Keeper:
    """학습 폴더를 드라이브에 옮겨 적고 되찾는다."""

    def __init__(self, drive: Path, out: Path) -> None:
        self.drive, self.out, self.last, self.seen = drive, out, 0.0, 0

    def notes(self) -> list[dict[str, Any]]:
        """적은 기록을 새것부터. 읽을 수 없는 기록은 건너뛴다."""
        found = []
        for slot in ("a", "b"):
            try:
                found.append(json.loads((self.drive / slot / "saved.json").read_text(encoding="utf-8")) | {"slot": slot})
            except (OSError, ValueError):
                pass
        return sorted(found, key=lambda n: n["count"], reverse=True)

    def save(self) -> str | None:
        """바뀐 것이 있으면 오래된 자리에 적는다."""
        state = self.out / "resume.pt"
        if not state.exists() or state.stat().st_mtime_ns == self.seen:
            return None
        stamp, notes = state.stat().st_mtime_ns, self.notes()
        slot = next((s for s in ("a", "b") if s not in {n["slot"] for n in notes}), None) or notes[-1]["slot"]
        folder = self.drive / slot
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "saved.json").write_text("", encoding="utf-8")  # 다 적기 전에는 쓸 수 없는 자리로 둔다
        # resume.pt를 먼저 적는다. 그 사이 best가 새로워져도 이어서 하면 같은 에폭을 다시 채점한다
        files = [state, self.out / "train_log.json", *sorted((self.out / "best").glob("*"))]
        sums = {str(f.relative_to(self.out).as_posix()): copy_over(f, folder / f.relative_to(self.out)) for f in files if f.is_file()}
        note = {"count": max((n["count"] for n in notes), default=0) + 1, "files": sums, "time": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
        (folder / "saved.json").write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")
        self.seen, self.last = stamp, time.time()
        return slot

    def restore(self) -> str | None:
        """가장 새로우면서 깨지지 않은 자리를 학습 폴더로 되돌린다."""
        if (self.out / "resume.pt").exists():
            return "이 컴퓨터"
        for note in self.notes():
            folder = self.drive / note["slot"]
            if all((folder / name).is_file() and sha256(folder / name) == want for name, want in note["files"].items()):
                for name in note["files"]:
                    copy_over(folder / name, self.out / name)
                return f"드라이브 {note['slot']} ({note['time']})"
            print(f"드라이브의 {note['slot']} 자리가 깨져 있어 건너뛴다", flush=True)
        return None

    def watch(self, stop: threading.Event) -> None:
        self.last = time.time()
        while not stop.wait(20):
            if time.time() - self.last >= SAVE_EVERY:
                self.try_save()

    def try_save(self) -> None:
        """드라이브가 잠깐 끊겨도 학습은 멈추지 않는다."""
        try:
            if slot := self.save():
                print(f"[드라이브 {slot}에 저장했다]", flush=True)
        except OSError as exc:
            self.last = time.time()
            print(f"[드라이브에 저장하지 못했다. 여유 공간과 휴지통을 본다: {exc}]", flush=True)


def check_data() -> None:
    """자료를 만들 때 manifest.json에 적은 SHA-256과 견준다. 만든 뒤에 바뀌었거나 반만 적힌 자료로 학습하지 않는다.

    다른 커밋에서 만든 자료로 이어 하는 것은 train_qwen_lora.py가 저장본의 SHA-256을 보고 막는다.
    """
    try:
        files = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))["files"]
        same = all(sha256(DATA / f"{name}.jsonl") == files[name]["sha256"] for name in ("train", "val"))
    except (OSError, ValueError, KeyError, TypeError):
        same = False
    if not same:
        raise SystemExit(f"{DATA.name}의 자료가 만들 때의 기록(manifest.json)과 다르거나 없다. 학습하지 않는다. prepare를 다시 한다")


def good_trial(log: dict[str, Any]) -> bool:
    """T4는 16비트에서 숫자가 넘칠 수 있다. 손실이 모두 숫자이고 줄었는지 본다."""
    losses = log.get("losses", [])
    return len(losses) >= 10 and all(math.isfinite(x) for x in losses) and sum(losses[-5:]) < sum(losses[:5])


def run_qwen(*args: Any) -> int:
    return subprocess.run([sys.executable, str(RUN), *map(str, args)], cwd=ROOT).returncode


def drop_fast() -> None:
    """빠른 계산 패키지를 뺀다. 없으면 transformers가 느린 기본 계산으로 돈다. 윈도우 PC에서도 그렇게 학습했다.

    계산은 fla-core에 들어 있어, flash-linear-attention만 빼면 그대로 빠른 계산으로 돈다.
    """
    subprocess.run(["uv", "pip", "uninstall", "--python", sys.executable, "flash-linear-attention", "fla-core"], check=True)


def add_fast() -> None:
    """빠른 계산 패키지를 넣는다. 이미 있으면 바로 끝난다. 전에 다 안 되어 drop_fast로 뺀 컴퓨터에서 다시 할 때 필요하다."""
    wanted = [x.split(";")[0].strip() for x in (ROOT / "scripts/training/qwen/requirements.txt").read_text(encoding="utf-8").splitlines() if x.startswith("flash-linear-attention")]
    subprocess.run(["uv", "pip", "install", "-q", "--python", sys.executable, *wanted], check=True)


def trial(drive: Path, epochs: int = 3) -> int:
    """16비트부터 해 보고 안 되면 4비트로, 그래도 안 되면 빠른 계산 패키지를 빼고 한다. 고른 것을 드라이브에 적어 다음 접속에서도 같은 설정을 쓴다."""
    check_data()
    chosen = drive / "setting.json"
    if chosen.exists():
        print(f"이미 골랐다: {chosen.read_text(encoding='utf-8')}\n바로 train을 한다")
        return 0
    add_fast()
    for fast, bits in ((True, 16), (True, 4), (False, 16), (False, 4)):
        name = f"{bits}비트, {'빠른' if fast else '기본'} 계산"
        if (fast, bits) == (False, 16):
            drop_fast()
        print(f"\n===== {name}으로 30단계 =====", flush=True)
        log_file = RUNS / "qwen4b_try/train_log.json"
        code = run_qwen("try", "--bits", bits)
        log = json.loads(log_file.read_text(encoding="utf-8")) if code == 0 and log_file.exists() else {}
        if good_trial(log):
            steps = math.ceil(sum(1 for _ in (DATA / "train.jsonl").open(encoding="utf-8")) / log["accum"]) * epochs
            pick = {"bits": bits, "fast": fast, "gpu": log["device"][0], "sec_per_step": log["sec_per_step"], "hours": round(steps * log["sec_per_step"] / 3600, 1), "peak_gb": log.get("peak_gb")}
            drive.mkdir(parents=True, exist_ok=True)
            chosen.write_text(json.dumps(pick, ensure_ascii=False), encoding="utf-8")
            print(f"\n{name}으로 정했다. 끝까지 약 {pick['hours']}시간 (확인 채점 빼고)")
            return 0
        print(f"{name}으로는 되지 않았다", flush=True)
    print("네 설정 모두 되지 않았다. 위의 글을 그대로 알려 준다", file=sys.stderr)
    return 1


def train(drive: Path) -> int:
    check_data()
    try:
        setting = json.loads((drive / "setting.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SystemExit("설정이 없다. try를 먼저 한다") from None
    keeper = Keeper(drive, RUNS / "qwen4b_v1")
    if (keeper.drive / "a").exists() or (keeper.drive / "b").exists():
        where = keeper.restore()
        if not where:
            raise SystemExit("드라이브에 저장한 것이 모두 깨져 있다. 처음부터 하려면 드라이브의 a, b 폴더 이름을 바꾼다")
        print(f"이어서 한다: {where}", flush=True)
    if not setting["fast"]:
        drop_fast()
    stop = threading.Event()
    watcher = threading.Thread(target=keeper.watch, args=(stop,), daemon=True)
    watcher.start()
    child = subprocess.Popen([sys.executable, str(RUN), "train", "--bits", str(setting["bits"])], cwd=ROOT)
    try:
        code = child.wait()
    except KeyboardInterrupt:  # 코랩의 멈춤 단추
        child.terminate()
        child.wait()
        code = 130
    stop.set()
    watcher.join()
    keeper.try_save()
    if code == 0:
        return pack(drive)
    print("학습이 멈췄다. 같은 칸을 다시 실행하면 이어서 한다", file=sys.stderr)
    return code


def pack(drive: Path) -> int:
    out = RUNS / "qwen4b_v1"
    if not (out / "train_log.json").exists():
        Keeper(drive, out).restore()
    try:
        log = json.loads((out / "train_log.json").read_text(encoding="utf-8"))
    except OSError:
        raise SystemExit("학습 결과가 없다") from None
    if len(log["losses"]) < log["total_steps"]:
        raise SystemExit(f"아직 끝나지 않았다 ({len(log['losses'])}/{log['total_steps']}단계). train을 다시 한다")
    made = RUNS / "qwen4b_v7_result.zip"
    with zipfile.ZipFile(made, "w") as z:
        for f in [out / "train_log.json", *sorted((out / "best").glob("*"))]:
            z.write(f, f.relative_to(out).as_posix())
    copy_over(made, drive / made.name)
    print(f"끝났다. 드라이브의 {drive.name}/{made.name} ({made.stat().st_size / 1e6:.0f}MB)을 내려받는다\nSHA-256 {sha256(made)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("prepare", "try", "train", "pack"))
    ap.add_argument("--drive", type=Path, required=True, help="드라이브에 저장할 폴더")
    a = ap.parse_args(argv)
    if not a.drive.parent.is_dir():
        raise SystemExit(f"{a.drive.parent}가 없다. 드라이브를 먼저 연결한다")
    if a.step == "prepare":
        code = run_qwen("prepare")
        if code == 0:
            check_data()
            print("v7 자료가 만들 때의 기록과 같다")
        return code
    return {"try": trial, "train": train, "pack": pack}[a.step](a.drive)


if __name__ == "__main__":
    sys.exit(main())
