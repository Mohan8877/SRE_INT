#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

if [[ ! -f .env ]]; then
  echo "ERROR: Missing .env. Copy .env.production.example to .env and configure strong secrets first." >&2
  exit 1
fi

if grep -q "replace_with_" .env; then
  echo "ERROR: .env still contains 'replace_with_' placeholder secrets. Replace all placeholders before starting." >&2
  exit 1
fi

mkdir -p .local/erasures .local/erasure-replica .local/collector-live .local/backups
chmod 700 .local .local/erasures .local/erasure-replica .local/backups

if [[ ! -f .local/cert.pem || ! -f .local/key.pem ]]; then
  echo "==> Generating internal TLS certificate (.local/cert.pem, .local/key.pem)..."
  openssl req -x509 -newkey rsa:2048 -nodes \
    -keyout .local/key.pem \
    -out .local/cert.pem \
    -days 825 \
    -subj "/CN=localhost" \
    -addext "subjectAltName=DNS:localhost,DNS:api,IP:127.0.0.1"
  chmod 600 .local/key.pem
  chmod 644 .local/cert.pem
fi

echo "==> Building application image (multi-stage frontend + backend)..."
./deploy/aws/dc build api

echo "==> Starting production stack..."
./deploy/aws/dc up -d --wait

echo "==> Running post-start verification..."
./deploy/aws/verify.sh
