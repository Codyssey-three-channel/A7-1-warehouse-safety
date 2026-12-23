# 운영 스크립트 가이드 (`scripts/ops/`)

## 1. 운영 배포 사전 검증 (`preflight_check.py`)
```bash
.venv/bin/python scripts/ops/preflight_check.py --env-file .env.prod --check-compose docker-compose.yml
```
- `APP_MODE=production`, 데모 플래그 해제, `APP_SECRET_KEY`/`EDGE_API_TOKEN`/`BOOTSTRAP_ADMIN_TOKEN`, `DATABASE_URL`·`LLM_RO_DATABASE_URL` 계정 분리 및 플레이스홀더, `CORS`, (`--check-compose` 시) Docker `:latest` 태그 혼입 차단.

## 2. 일일 백업 · 무결성 검증 · 월간 복구 리허설 (`backup_restore.sh`)
```cron
# /etc/cron.d/safety-cv-backup (매일 02:30 KST / 17:30 UTC)
30 17 * * * backupuser cd /opt/safety-cv && COMPOSE_CMD="docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod --profile central" BACKUP_ROOT=/srv/backups bash scripts/ops/backup_restore.sh backup >> /var/log/safety-cv-backup.log 2>&1
```
- 백업 완료 후 `SHA256SUMS` 자동 생성, 기본 30일 경과 백업 정리 (`BACKUP_RETENTION_DAYS`).
- **월 1회 복구 리허설 권장:** 별도 빈 DB(`restore_test`)에 `restore` 실행 → 행 수 및 최근 `approval_snapshots` 해시 대조.
- `COMPOSE_CMD`를 주면 컨테이너 안의 DB와 사진 저장소(증거 사진, 보고서 PDF)를 함께 백업하고 복구한다. DB나 저장소가 컨테이너 밖에 있으면 `DATABASE_URL`, `STORAGE_DIR`을 쓴다.
- 백업에는 사람이 나온 사진이 들어 있다. 접근 권한을 제한한다. 지운 사진도 백업 보관 기간만큼 더 남는다.

복구는 worker를 멈추고 한다. 지금 DB의 내용이 백업 때의 것으로 바뀐다.

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod --profile central stop worker-default worker-cv
```

```bash
COMPOSE_CMD="docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod --profile central" bash scripts/ops/backup_restore.sh restore /srv/backups/<시각>
```

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod --profile central up -d
```
