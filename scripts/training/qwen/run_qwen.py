#!/usr/bin/env python3
"""Qwen3.5 파인튜닝을 단계마다 명령 하나로 돌린다. 윈도우에서는 windows/qwen.ps1이 이 파일을 부른다.

  check   GPU, 디스크, Ollama를 보고 어떤 크기로 학습할지 정한다
  prepare 바탕 모델과 변환 도구를 받고 학습 자료를 만든다
  base    바탕 모델을 GGUF로 줄여 Ollama에 올린다. 학습 전에 이 길이 열리는지 본다
  try     30단계만 학습해 메모리와 걸리는 시간을 잰다
  train   끝까지 학습한다. 멈추면 같은 명령으로 이어서 한다
  export  배운 것을 합치고 줄여 Ollama에 올린다
  eval    학습 전과 후를 재서 report.md를 만든다
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MODELS = {
    "4b": {"repo": "Qwen/Qwen3.5-4B", "revision": "851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a", "gb": 9.4},
    "9b": {"repo": "Qwen/Qwen3.5-9B", "revision": "c202236235762e1c871ad0ccb60c8ee5ba337b9a", "gb": 19.4},
}
# (GPU 메모리 GB 이상, 비트). 모델 크기에 학습용 여유 2~4GB를 더한 어림이다. 실제 값은 try로 잰다
FITS = {"4b": ((12, 16), (7.5, 8)), "9b": ((23, 16), (15, 8))}
LLAMA_TAG = "b13682"
LLAMA_BIN = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_TAG}/llama-{LLAMA_TAG}-bin-win-cpu-x64.zip"
LLAMA_BIN_SHA = "c18a6b8f911517735661d5e8715c7f9a6136fc80e50a36431556f114ad29d56d"
LLAMA_SRC = f"https://github.com/ggml-org/llama.cpp/archive/refs/tags/{LLAMA_TAG}.zip"
LLAMA_DIR = ROOT / "models" / f"llama.cpp-{LLAMA_TAG}"
VERSION = os.environ.get("A7_QWEN_VERSION", "v7")  # 학습 자료의 판. gh_train.py가 정한다
DATA = ROOT / f"data/processed/llm_qwen_{VERSION}"


def paths(size: str) -> dict[str, Path]:
    return {"model": ROOT / f"models/Qwen3.5-{size.upper()}", "try": ROOT / f"runs/qwen{size}_try", "train": ROOT / f"runs/qwen{size}_v1",
            "base_gguf": ROOT / f"models/a7-qwen3.5-{size}-base", "gguf": ROOT / f"models/a7-qwen3.5-{size}-v1", "eval": ROOT / f"runs/eval_qwen{size}_v1"}


def tag(size: str, version: str) -> str:
    return f"a7-qwen3.5-{size}:{version}"


def pick_bits(size: str, vram_gb: float) -> int | None:
    """들어가는 가장 큰 비트. 없으면 None. 4비트는 저절로 고르지 않는다."""
    return next((bits for need, bits in FITS[size] if vram_gb >= need), None)


def vram_gb() -> tuple[float, str]:
    """(가장 큰 GPU의 전체 메모리, 이름)"""
    import torch

    if not torch.cuda.is_available():
        return 0.0, "없음"
    best = max(range(torch.cuda.device_count()), key=lambda i: torch.cuda.get_device_properties(i).total_memory)
    return torch.cuda.get_device_properties(best).total_memory / 2**30, torch.cuda.get_device_name(best)


def run(*command: Any, cwd: Path = ROOT) -> None:
    words = [str(c) for c in command]
    print(">", " ".join(words), flush=True)
    code = subprocess.run(words, cwd=cwd, env=os.environ | {"PYTHONUTF8": "1", "PYTHONPATH": str(ROOT / "backend")}).returncode
    if code == 3:
        raise SystemExit("시간이 다 되어 멈췄다. 같은 명령으로 이어서 한다")
    if code:
        raise SystemExit(f"실패했다 (코드 {code}). 위의 오류를 본다")


def script(name: str, *args: Any) -> None:
    run(sys.executable, HERE / name, *args)


def ollama_ready() -> bool:
    try:
        with urllib.request.urlopen(f"{os.environ.get('OLLAMA_BASE_URL', 'http://127.0.0.1:11434')}/api/version", timeout=3):
            return True
    except OSError:
        return False


def need_ollama() -> None:
    if not shutil.which("ollama") or not ollama_ready():
        raise SystemExit("Ollama가 없거나 꺼져 있다. https://ollama.com/download 에서 설치하고 켠 뒤 새 창에서 다시 한다")


def check(size: str, bits: int | None) -> int | None:
    gb, name = vram_gb()
    free = shutil.disk_usage(ROOT).free / 1e9
    chosen = bits or pick_bits(size, gb)
    print(f"GPU: {name} ({gb:.1f}GB)\n디스크 여유: {free:.0f}GB (넉넉히 {MODELS[size]['gb'] * 5:.0f}GB 필요)")
    print(f"Ollama: {'켜져 있다' if ollama_ready() else '없거나 꺼져 있다 (base, export, eval에 필요)'}")
    print(f"학습 자료: {'있다' if (DATA / 'train.jsonl').exists() else '아직 없다 (prepare)'}")
    print(f"{size} 학습: {f'{chosen}비트로 한다' if chosen else '이 GPU로는 안 된다. 메모리가 더 큰 GPU가 필요하다'}")
    return chosen


def download(url: str, to: Path, sha: str | None = None) -> None:
    if not to.exists():
        print(f"받는 중: {url}", flush=True)
        tmp = to.with_suffix(".part")
        with urllib.request.urlopen(url) as r, tmp.open("wb") as f:
            shutil.copyfileobj(r, f)
        tmp.replace(to)
    if sha and hashlib.sha256(to.read_bytes()).hexdigest() != sha:
        to.unlink()
        raise SystemExit(f"{to.name}의 SHA-256이 다르다. 지웠으니 다시 한다")


def get_llama() -> None:
    """변환 스크립트와 llama-quantize만 푼다. 원본 전체는 윈도우의 경로 길이 제한에 걸릴 수 있다."""
    if (LLAMA_DIR / "ready").exists():
        return
    LLAMA_DIR.mkdir(parents=True, exist_ok=True)
    download(LLAMA_SRC, LLAMA_DIR / "src.zip")
    with zipfile.ZipFile(LLAMA_DIR / "src.zip") as z:
        for item in z.infolist():
            name = item.filename.split("/", 1)[-1]
            if item.is_dir() or not (name == "convert_hf_to_gguf.py" or name.startswith(("conversion/", "gguf-py/"))):
                continue
            target = (LLAMA_DIR / name).resolve()
            if LLAMA_DIR.resolve() not in target.parents:
                raise SystemExit(f"이상한 경로가 들어 있다: {name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(item))
    if os.name == "nt":
        download(LLAMA_BIN, LLAMA_DIR / "bin.zip", LLAMA_BIN_SHA)
        with zipfile.ZipFile(LLAMA_DIR / "bin.zip") as z:
            z.extractall(LLAMA_DIR / "bin")
    (LLAMA_DIR / "ready").touch()


def prepare(size: str) -> None:
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")  # 회사망에서 xet 주소가 막혀 멈춘 적이 있다. 보통 주소로 받는다
    from huggingface_hub import snapshot_download

    need = MODELS[size]
    print(f"{need['repo']}를 받는다 ({need['gb']}GB). 받다 멈추면 같은 명령으로 이어서 받는다", flush=True)
    snapshot_download(need["repo"], revision=need["revision"], local_dir=paths(size)["model"])
    get_llama()
    script("build_llm_dataset.py", "--version", VERSION, "--out", DATA)


def to_ollama(size: str, out: Path, version: str, adapter: Path | None, llama: Path) -> None:
    need_ollama()
    script("export_qwen_gguf.py", "--base", paths(size)["model"], "--llama-cpp", llama, "--out", out, *(["--adapter", adapter] if adapter else []))
    run("ollama", "create", tag(size, version), "-f", "Modelfile", cwd=out)


def train(size: str, bits: int | None, extra: list[str], trial: bool) -> None:
    chosen = check(size, bits)
    if not chosen:
        raise SystemExit(1)
    if os.name == "nt":  # 학습하는 동안 윈도우가 잠들지 않게 한다. 이 프로그램이 끝나면 저절로 풀린다
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
    out = paths(size)["try" if trial else "train"]
    if trial and out.exists():
        shutil.rmtree(out)  # 시험 결과는 설정을 바꿔 가며 다시 잰다. 이어서 하지 않는다
    script("train_qwen_lora.py", "--model", paths(size)["model"], "--data", DATA, "--out", out, "--bits", chosen, *(["--max-steps", 30, "--val-limit", 30] if trial else []), *extra)
    if trial:
        log = json.loads((out / "train_log.json").read_text(encoding="utf-8"))
        steps = -(-sum(1 for _ in (DATA / "train.jsonl").open(encoding="utf-8")) // log["accum"]) * 3
        print(f"가장 많이 쓴 GPU 메모리: {', '.join(map(str, log.get('peak_gb', [])))}GB\n한 단계 {log['sec_per_step']}초, 끝까지 {steps}단계 -> 약 {steps * log['sec_per_step'] / 3600:.1f}시간 (확인 채점 빼고)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("check", "prepare", "base", "try", "train", "export", "eval"))
    ap.add_argument("--size", choices=tuple(MODELS), default="4b")
    ap.add_argument("--bits", type=int, choices=(16, 8, 4), default=None, help="적지 않으면 GPU 메모리를 보고 정한다")
    ap.add_argument("--gpt", action="store_true", help="eval에서 GPT도 잰다 (.env의 COPA 키, 사용량 차감)")
    ap.add_argument("--llama-cpp", type=Path, default=LLAMA_DIR)
    a, extra = ap.parse_known_args(argv)
    if extra and a.step not in ("try", "train"):
        ap.error(f"모르는 값: {' '.join(extra)}")
    p = paths(a.size)
    if a.step in ("base", "try", "train", "export") and not (p["model"] / "config.json").exists():
        raise SystemExit("바탕 모델이 없다. prepare를 먼저 한다")
    if a.step == "check":
        check(a.size, a.bits)
    elif a.step == "prepare":
        prepare(a.size)
    elif a.step == "base":
        to_ollama(a.size, p["base_gguf"], "base", None, a.llama_cpp)
    elif a.step in ("try", "train"):
        train(a.size, a.bits, extra, a.step == "try")
    elif a.step == "export":
        if not (p["train"] / "best/adapter_model.safetensors").exists():
            raise SystemExit("학습 결과가 없다. train을 먼저 끝낸다")
        to_ollama(a.size, p["gguf"], "v1", p["train"] / "best", a.llama_cpp)
    else:
        need_ollama()
        script("evaluate_qwen.py", "--base", f"ollama:{tag(a.size, 'base')}", "--tuned", f"ollama:{tag(a.size, 'v1')}", "--out", p["eval"], *(["--gpt"] if a.gpt else []))
        print(f"결과: {p['eval'] / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
