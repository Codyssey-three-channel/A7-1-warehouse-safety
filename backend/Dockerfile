FROM python:3.12-slim
WORKDIR /app

# 비루트 실행 계정 생성 (최소 권한)
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser

# 공식 보고서 PDF의 한글 글꼴
RUN apt-get update && apt-get install -y --no-install-recommends fonts-nanum && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 학습한 RF-DETR 가중치를 서버에서 돌릴 때만 켠다 (이미지가 커진다)
ARG WITH_DETECTOR=0
COPY requirements-detector.txt .
RUN if [ "$WITH_DETECTOR" = 1 ]; then \
      apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/* \
      && pip install --no-cache-dir -r requirements-detector.txt; \
    fi
# 폐쇄망에서 추가 설치나 내려받기를 시도하지 않게 한다
ENV YOLO_CONFIG_DIR=/tmp/ultralytics YOLO_AUTOINSTALL=false YOLO_OFFLINE=true HF_HUB_OFFLINE=1 MPLCONFIGDIR=/tmp/matplotlib

COPY alembic.ini ./alembic.ini
COPY alembic ./alembic
COPY app ./app
RUN mkdir -p /app/data/storage && chown -R appuser:appgroup /app

USER appuser
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)" || exit 1

# 인메모리 SSE 브로커 사용 중이므로 단일 워커 명시 (Redis Pub/Sub 전환 후 확장 가능)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
