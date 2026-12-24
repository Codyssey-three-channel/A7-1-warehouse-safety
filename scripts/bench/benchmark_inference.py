#!/usr/bin/env python3
"""전용 서버(Tier 1 GPU / Tier 2 CPU) 탐지기·Ollama 추론 벤치마크 하니스 (Q41).

사용 예:
  # 샌드박스/로컬 Mock 기준선 측정
  PYTHONPATH=backend .venv/bin/python scripts/bench/benchmark_inference.py --runs 20

  # 현장 서버 Ollama 실측 (Tier 1 기본 qwen3:4b vs 비교군 gemma3:4b)
  PYTHONPATH=backend .venv/bin/python scripts/bench/benchmark_inference.py \
    --llm-mode ollama --ollama-url http://127.0.0.1:11434 --ollama-model qwen3:4b --runs 10
"""
# 참고한 원본 (표: docs/code_origins.md)
# - giyeop scripts/bench/benchmark_inference.py (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 git blame으로 본다.

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.adapters import get_detector_adapter  # noqa: E402
from app.services.scene_renderer import render_warehouse_scene  # noqa: E402


def pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 2)


def bench_detector(runs: int) -> dict:
    adapter = get_detector_adapter()
    frame = render_warehouse_scene("CAM-01 EXIT & 5S", "exit_blocked")
    # warm-up
    adapter.detect(frame, 0.40)
    ms_list: list[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        adapter.detect(frame, 0.40)
        ms_list.append((time.perf_counter() - t0) * 1000.0)
    return {
        "model_id": adapter.model_id,
        "runs": runs,
        "p50_ms": pct(ms_list, 50),
        "p95_ms": pct(ms_list, 95),
        "mean_ms": round(statistics.mean(ms_list), 2),
    }


def bench_ollama(base_url: str, model: str, runs: int) -> dict:
    prompt = (
        "JSON만 반환: table은 events, filter는 alert_level=PRIORITY. "
        "사용자 질문: 우선 확인 미완료 알림 보여줘"
    )
    url = base_url.rstrip("/") + "/api/generate"
    ms_list: list[float] = []
    valid_json = 0
    for _ in range(runs):
        payload = json.dumps(
            {
                "model": model,
                "prompt": prompt,
                "format": "json",
                "stream": False,
                "options": {"num_ctx": 4096, "temperature": 0},
            }
        ).encode("utf-8")
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = json.loads(resp.read())
        ms_list.append((time.perf_counter() - t0) * 1000.0)
        try:
            json.loads(body.get("response", ""))
            valid_json += 1
        except Exception:
            pass
    return {
        "model": model,
        "runs": runs,
        "valid_json_rate": round(valid_json / max(1, runs), 3),
        "p50_ms": pct(ms_list, 50),
        "p95_ms": pct(ms_list, 95),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="CV/LLM 추론 지연 벤치마크")
    parser.add_argument("--runs", type=int, default=15)
    parser.add_argument("--llm-mode", choices=("skip", "ollama"), default="skip")
    parser.add_argument("--ollama-url", default=os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434"))
    parser.add_argument("--ollama-model", default=os.environ.get("OLLAMA_MODEL", "qwen3:4b"))
    args = parser.parse_args()

    out = {"detector": bench_detector(args.runs)}
    if args.llm_mode == "ollama":
        out["ollama"] = bench_ollama(args.ollama_url, args.ollama_model, min(args.runs, 10))
    else:
        out["ollama"] = {"skipped": True, "reason": "Ollama 미실행 환경 (--llm-mode ollama 로 현장 서버 실측)"}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
