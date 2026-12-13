#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

echo "==> Stopping services gracefully (preserving PostgreSQL, Redis, and model volumes)..."
exec ./deploy/aws/dc stop
