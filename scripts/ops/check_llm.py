#!/usr/bin/env python3
"""LLM 연결 확인. .env의 설정으로 질문 하나를 보내고 답을 보여 준다. 키는 화면에 찍지 않는다.

  PYTHONPATH=backend python scripts/ops/check_llm.py
  PYTHONPATH=backend python scripts/ops/check_llm.py "점검 불가였던 기록 보여줘"

저장소 폴더에서 실행한다. api면 사용량이 한 번 차감된다. 질문에 실제 구역이나 사람 이름을 쓰지 않는다
(여기서는 화면과 달리 별칭으로 바꾸지 않는다).
"""
# 참고한 원본 (표: docs/code_origins.md)
# - 세 저장소를 합치면서 새로 만들었다.
from __future__ import annotations

import sys
import time

from app.core.config import get_settings
from app.services.adapters import LocalLLMAdapter


def main() -> int:
    question = sys.argv[1] if len(sys.argv) > 1 else "아직 조치하지 않은 우선 확인 알림 보여줘"
    s = get_settings()
    where = {"api": f"{s.llm_api_base_url} · {s.llm_api_model}", "ollama": f"{s.ollama_base_url} · {s.ollama_model}"}.get(s.llm_backend.lower())
    if where is None:
        print(f"LLM_BACKEND={s.llm_backend} 입니다. .env에서 api 또는 ollama로 바꾸세요 (docs/llm_connection.md).", file=sys.stderr)
        return 1
    print(f"{s.llm_backend}: {where}\n질문: {question}")
    began = time.monotonic()
    try:
        plan, model = LocalLLMAdapter().generate_query_plan(question)
    except RuntimeError as exc:
        print(f"실패: {exc}", file=sys.stderr)
        return 1
    if model.startswith("mock"):
        print("실패: 진짜 LLM이 아니라 모의 답이 나왔습니다. 주소와 모델이 켜져 있는지 확인하세요.", file=sys.stderr)
        return 1
    print(f"답({time.monotonic() - began:.1f}초, {model}): {plan}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
