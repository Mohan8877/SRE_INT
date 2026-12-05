#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export COMPOSE_PROJECT_NAME="sre-verify-$(date +%s)-$$"
export UI_PORT=19443 CHECKOUT_HOST_PORT=16050 CART_HOST_PORT=18070
export COLLECTOR_STATE="./.local/$COMPOSE_PROJECT_NAME"
mkdir -m 700 "$COLLECTOR_STATE"
# Volumes belong exclusively to the test project created for this invocation.
trap 'docker compose down --volumes >/dev/null' EXIT
docker compose up -d --wait --wait-timeout 120
.venv/bin/python tests/verify.py
