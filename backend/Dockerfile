FROM python:3.12-slim
WORKDIR /app

# 비루트 실행 계정 생성 (최소 권한)
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser

# 공식 보고서 PDF의 한글 글꼴
RUN apt-get update && apt-get install -y --no-install-recommends fonts-nanum && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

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
