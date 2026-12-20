# 운영 스크립트 가이드 (`scripts/ops/`)

## 1. 운영 배포 사전 검증 (`preflight_check.py`)
```bash
.venv/bin/python scripts/ops/preflight_check.py --env-file .env.prod --check-compose docker-compose.yml
```
- `APP_MODE=production`, 데모 플래그 해제, `APP_SECRET_KEY`/`EDGE_API_TOKEN`/`BOOTSTRAP_ADMIN_TOKEN`, `DATABASE_URL`·`LLM_RO_DATABASE_URL` 계정 분리 및 플레이스홀더, `CORS`, (`--check-compose` 시) Docker `:latest` 태그 혼입 차단.

## 2. 일일 백업 · 무결성 검증 · 월간 복구 리허설 (`backup_restore.sh`)
```cron
# /etc/cron.d/safety-cv-backup (매일 02:30 KST / 17:30 UTC)
30 17 * * * backupuser BACKUP_ROOT=/srv/backups DATABASE_URL=postgresql://... MINIO_ALIAS=localminio bash /opt/safety-cv/scripts/ops/backup_restore.sh backup >> /var/log/safety-cv-backup.log 2>&1
```
- 백업 완료 후 `SHA256SUMS` 자동 생성, 기본 30일 경과 백업 정리 (`BACKUP_RETENTION_DAYS`).
- **월 1회 복구 리허설 권장:** 별도 빈 DB(`restore_test`)에 `restore` 실행 → 행 수 및 최근 `approval_snapshots` 해시 대조.
- **MinIO 버전닝 권장:** `mc version enable localminio/assets-persistent` (승인 보고서 PDF/증빙 오삭제 방지).
