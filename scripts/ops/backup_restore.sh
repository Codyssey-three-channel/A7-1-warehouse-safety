#!/usr/bin/env bash
# 현장 안전선 CV 점검 시스템 — 백업 · 복구 · 무결성 검증 CLI (Phase B)
#
# 사용 예:
#   일일 백업:   BACKUP_ROOT=/srv/backups DATABASE_URL=postgresql://... STORAGE_DIR=/data/storage \
#                  bash scripts/ops/backup_restore.sh backup
#   SHA256 검증: bash scripts/ops/backup_restore.sh verify /srv/backups/20261220T020000Z
#   복구 리허설: DATABASE_URL=postgresql://.../restore_test bash scripts/ops/backup_restore.sh restore /srv/backups/20261220T020000Z
#   Docker 운영: COMPOSE_CMD="docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod --profile central" \
#                  BACKUP_ROOT=/srv/backups bash scripts/ops/backup_restore.sh backup
#   드라이런:    DRY_RUN=1 bash scripts/ops/backup_restore.sh backup

set -euo pipefail

CMD="${1:-}"
BACKUP_ROOT="${BACKUP_ROOT:-./backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
DRY_RUN="${DRY_RUN:-0}"

usage() {
  cat <<'EOF'
Usage:
  backup_restore.sh backup
  backup_restore.sh verify <backup_dir>
  backup_restore.sh restore <backup_dir>
Env:
  BACKUP_ROOT, BACKUP_RETENTION_DAYS (default 30), DATABASE_URL, STORAGE_DIR, DRY_RUN=1
  (Docker) COMPOSE_CMD  예: "docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod --profile central"
           DB와 사진 저장소가 컨테이너 안에 있을 때 쓴다. DATABASE_URL, STORAGE_DIR은 필요 없다
EOF
}

run_cmd() {
  if [[ "$DRY_RUN" == "1" ]]; then
    echo "[DRY-RUN] $*"
  else
    "$@"
  fi
}

case "$CMD" in
  backup)
    TS="$(date -u +%Y%m%dT%H%M%SZ)"
    DEST="${BACKUP_ROOT}/${TS}"
    echo "[INFO] Backup destination: ${DEST}"
    run_cmd mkdir -p "${DEST}"

    if [[ -n "${COMPOSE_CMD:-}" ]]; then
      if [[ "$DRY_RUN" == "1" ]]; then
        echo "[DRY-RUN] ${COMPOSE_CMD} 안의 DB와 사진 저장소를 백업"
      else
        ${COMPOSE_CMD} exec -T postgres pg_dump -U app_migrator --format=custom --no-owner safety_cv > "${DEST}/database.dump"
        ${COMPOSE_CMD} exec -T api python -m app.storage_backup export > "${DEST}/objects.tar"
      fi
    elif [[ -n "${DATABASE_URL:-}" ]]; then
      if [[ "${DATABASE_URL}" == postgresql* ]]; then
        run_cmd pg_dump --format=custom --no-owner --no-privileges --file "${DEST}/database.dump" "${DATABASE_URL}"
      elif [[ "${DATABASE_URL}" == sqlite:///* ]]; then
        SQLITE_PATH="${DATABASE_URL#sqlite:///}"
        if [[ -f "${SQLITE_PATH}" ]]; then
          run_cmd cp -a "${SQLITE_PATH}" "${DEST}/database.sqlite"
        else
          echo "[ERROR] SQLite DB 파일 없음: ${SQLITE_PATH}" >&2
          exit 2
        fi
      fi
    else
      echo "[WARN] DATABASE_URL 미설정 — DB 덤프 생략"
    fi

    if [[ -n "${STORAGE_DIR:-}" && -d "${STORAGE_DIR}" ]]; then
      run_cmd tar -czf "${DEST}/storage.tar.gz" -C "${STORAGE_DIR}" .
    fi

    if [[ "$DRY_RUN" != "1" ]]; then
      (cd "${DEST}" && find . -maxdepth 2 -type f ! -name 'SHA256SUMS' -print0 | sort -z | xargs -0 -r sha256sum > SHA256SUMS)
      echo "[OK] SHA256SUMS 생성 완료: ${DEST}/SHA256SUMS"
      find "${BACKUP_ROOT}" -mindepth 1 -maxdepth 1 -type d -mtime "+${RETENTION_DAYS}" -exec rm -rf {} +
    fi
    ;;

  verify)
    SRC="${2:-}"
    if [[ -z "$SRC" || ! -d "$SRC" || ! -f "$SRC/SHA256SUMS" ]]; then
      echo "[ERROR] 유효한 백업 디렉터리 또는 SHA256SUMS 없음: ${SRC}" >&2
      exit 2
    fi
    (cd "$SRC" && sha256sum -c SHA256SUMS)
    echo "[OK] 백업 무결성 검증 통과: ${SRC}"
    ;;

  restore)
    SRC="${2:-}"
    if [[ -z "$SRC" || ! -d "$SRC" ]]; then
      echo "[ERROR] 유효한 백업 디렉터리 없음: ${SRC}" >&2
      exit 2
    fi
    if [[ -f "$SRC/SHA256SUMS" ]]; then
      (cd "$SRC" && sha256sum -c SHA256SUMS)
    fi
    if [[ -n "${COMPOSE_CMD:-}" ]]; then
      # 지금 DB의 표를 백업 때의 내용으로 바꾼다. 실행 전에 worker를 멈춘다
      run_cmd ${COMPOSE_CMD} exec -T postgres pg_restore -U app_migrator --clean --if-exists --no-owner --exit-on-error --single-transaction -d safety_cv < "${SRC}/database.dump"
      run_cmd ${COMPOSE_CMD} exec -T api python -m app.storage_backup import < "${SRC}/objects.tar"
    elif [[ -f "$SRC/database.dump" ]]; then
      if [[ -z "${DATABASE_URL:-}" ]]; then
        echo "[ERROR] restore 시 대상 DATABASE_URL 필수" >&2
        exit 2
      fi
      run_cmd pg_restore --clean --if-exists --no-owner --dbname "${DATABASE_URL}" "${SRC}/database.dump"
    elif [[ -f "$SRC/database.sqlite" ]]; then
      if [[ -z "${RESTORE_SQLITE_PATH:-}" ]]; then
        echo "[ERROR] SQLite 복구 시 RESTORE_SQLITE_PATH 필수" >&2
        exit 2
      fi
      run_cmd cp -a "${SRC}/database.sqlite" "${RESTORE_SQLITE_PATH}"
    fi
    if [[ -f "$SRC/storage.tar.gz" && -n "${RESTORE_STORAGE_DIR:-}" ]]; then
      run_cmd mkdir -p "${RESTORE_STORAGE_DIR}"
      run_cmd tar -xzf "${SRC}/storage.tar.gz" -C "${RESTORE_STORAGE_DIR}"
    fi
    echo "[OK] 복구 완료: ${SRC}"
    ;;

  *)
    usage
    exit 1
    ;;
esac
