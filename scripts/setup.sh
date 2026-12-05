#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 scripts/configure.py
uv venv --allow-existing --python 3.12 .venv
uv pip install -r tests/requirements.txt
mkdir -p .local/proto
.venv/bin/python -m grpc_tools.protoc -I tests --python_out=.local/proto --grpc_python_out=.local/proto tests/demo.proto
(cd frontend && npm ci --no-audit --no-fund && npm run build)
docker compose build api
