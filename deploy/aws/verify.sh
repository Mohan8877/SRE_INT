#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

set -a
# shellcheck disable=SC1091
source .env
set +a

echo "==> 1. Verifying frozen ML models and CPU parity inside worker..."
./deploy/aws/dc exec -T worker python -m backend.model_verify --mode "${MODEL_MODE:-all}"

echo "==> 2. Checking PostgreSQL and Redis readiness..."
./deploy/aws/dc exec -T db pg_isready -U postgres -d sre
./deploy/aws/dc exec -T redis redis-cli -a "${REDIS_PASS}" ping | grep -q PONG

echo "==> 3. Checking internal HTTPS API readiness..."
curl -fsS --cacert .local/cert.pem -o /dev/null "https://127.0.0.1:${UI_PORT:-18443}/"
echo "Internal API HTTPS check: OK"

echo "==> 4. Container status:"
./deploy/aws/dc ps
