#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

if ./deploy/aws/dc ps --status running | grep -q "db"; then
  echo "==> Running pre-update encrypted backup..."
  ./deploy/aws/backup.sh || {
    echo "WARNING: Pre-update backup failed or skipped; check BACKUP_KEY/BACKUP_SIGNING_KEY." >&2
  }
fi

echo "==> Rebuilding application image..."
./deploy/aws/dc build api

echo "==> Recreating updated containers without removing volumes..."
./deploy/aws/dc up -d --wait

echo "==> Verifying updated deployment..."
./deploy/aws/verify.sh
