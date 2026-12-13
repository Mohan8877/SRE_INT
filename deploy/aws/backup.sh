#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

set -a
# shellcheck disable=SC1091
source .env
set +a

if [[ -z "${BACKUP_KEY:-}" || -z "${BACKUP_SIGNING_KEY:-}" || "${BACKUP_KEY}" == replace_with_* ]]; then
  echo "ERROR: BACKUP_KEY and BACKUP_SIGNING_KEY must be set in .env to run encrypted backups." >&2
  exit 1
fi

echo "==> Creating encrypted PostgreSQL + model backup..."
SOURCE_REV="$(git rev-parse HEAD 2>/dev/null || echo unknown)"
./deploy/aws/dc run --rm \
  -e PGHOST=db \
  -e PGPASSWORD="${PG_ADMIN}" \
  -e SOURCE_REVISION="${SOURCE_REV}" \
  -e BACKUP_KEY="${BACKUP_KEY}" \
  -e BACKUP_SIGNING_KEY="${BACKUP_SIGNING_KEY}" \
  -e PG_ADMIN="${PG_ADMIN}" \
  worker python -m backend.backup_scheduler --dest /app/.local/backups --interval-seconds 3600 --max-runs 1

LATEST_RUN=$(ls -1dt .local/backups/backup-* 2>/dev/null | head -n 1 || true)
if [[ -n "$LATEST_RUN" ]]; then
  echo "==> Verifying backup manifest signature & hashes ($LATEST_RUN)..."
  ./deploy/aws/dc run --rm \
    -e BACKUP_KEY="${BACKUP_KEY}" \
    -e BACKUP_SIGNING_KEY="${BACKUP_SIGNING_KEY}" \
    worker python -m backend.backup_scheduler --verify "/app/${LATEST_RUN}"

  if [[ -n "${S3_BACKUP_BUCKET:-}" ]] && command -v aws >/dev/null 2>&1; then
    echo "==> Syncing encrypted backup to S3 (${S3_BACKUP_BUCKET}) using IAM instance role..."
    aws s3 sync "${LATEST_RUN}" "s3://${S3_BACKUP_BUCKET}/$(basename "$LATEST_RUN")/" --only-show-errors
  fi
fi
