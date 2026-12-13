#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

./deploy/aws/dc ps
echo ""
docker stats --no-stream --format "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.PIDs}}" || true
