#!/usr/bin/env bash
set -euo pipefail

# Usage:
#   bash deploy/aws/upload.sh ubuntu@SERVER_IP /path/to/sre-aws.pem "/path/to/.local" [all|metrics]

if [[ $# -lt 3 || $# -gt 4 ]]; then
  echo "Usage: $0 <user@host> <pem_key> <local_artifacts_dir> [all|metrics]" >&2
  exit 2
fi

TARGET="$1"
PEM_KEY="$2"
LOCAL_DIR="$3"
MODEL_MODE="${4:-all}"

if [[ "$MODEL_MODE" != "all" && "$MODEL_MODE" != "metrics" ]]; then
  echo "ERROR: MODEL_MODE must be 'all' or 'metrics' (got: $MODEL_MODE)" >&2
  exit 2
fi

if [[ ! -f "$PEM_KEY" ]]; then
  echo "ERROR: PEM key not found: $PEM_KEY" >&2
  exit 1
fi
chmod 600 "$PEM_KEY"

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
REMOTE_DIR="~/SRE_INT"
SSH_OPTS=(-i "$PEM_KEY" -o StrictHostKeyChecking=accept-new -o BatchMode=yes)

# Expected frozen SHA-256 hashes
HASH_GRU="ef34a2908e39ac0df273ecdcae9f938d263c7a596e52c674474eaf5eba303aad"
HASH_PKL="b53b15c11c071fc84b63c946c4da1a67deae558925b90b2f29a5aaa2bb719733"
HASH_HDFS_PT="481034aca47e81b3c73bdfb40e1e411f63d880c99df92274debbff1d310f2c74"
HASH_HDFS_JSON="7f4fbca50fa0d0fae5f2d9d440d50224678e3f7463a476a1faab31cb62786e6e"

verify_local_sha() {
  local file="$1"
  local expected="$2"
  if [[ ! -f "$file" ]]; then
    echo "ERROR: Missing required model artifact: $file" >&2
    exit 1
  fi
  local actual
  actual="$(sha256sum "$file" | awk '{print $1}')"
  if [[ "$actual" != "$expected" ]]; then
    echo "ERROR: SHA-256 mismatch for $file (expected $expected, got $actual)" >&2
    exit 1
  fi
  echo "Verified local SHA-256: $file"
}

echo "==> Validating selected model artifacts locally (MODEL_MODE=$MODEL_MODE)..."
verify_local_sha "${LOCAL_DIR}/metrics_phase4_v2/gru_forecaster.pt" "$HASH_GRU"
verify_local_sha "${LOCAL_DIR}/metrics_phase4_v2/phase4_bundle.pkl" "$HASH_PKL"
if [[ "$MODEL_MODE" == "all" ]]; then
  verify_local_sha "${LOCAL_DIR}/hdfs/transformer_val.pt" "$HASH_HDFS_PT"
  verify_local_sha "${LOCAL_DIR}/hdfs/frozen_bundle.json" "$HASH_HDFS_JSON"
fi

echo "==> Preparing remote workspace directories on ${TARGET}..."
ssh "${SSH_OPTS[@]}" "$TARGET" "mkdir -p ${REMOTE_DIR}/.local/metrics_phase4_v2 ${REMOTE_DIR}/.local/hdfs && chmod 700 ${REMOTE_DIR}/.local"

echo "==> Syncing application source code (excluding secrets, DBs, venvs, node_modules, dist)..."
rsync -avz --delete \
  -e "ssh -i ${PEM_KEY} -o StrictHostKeyChecking=accept-new -o BatchMode=yes" \
  --exclude='.git/' \
  --exclude='.local/' \
  --exclude='.env' \
  --exclude='.env.*' \
  --include='.env.example' \
  --include='.env.production.example' \
  --exclude='.venv/' \
  --exclude='.venv-ml/' \
  --exclude='**/__pycache__/' \
  --exclude='**/*.py[cod]' \
  --exclude='.ruff_cache/' \
  --exclude='.pytest_cache/' \
  --exclude='frontend/node_modules/' \
  --exclude='frontend/dist/' \
  --exclude='*.pem' \
  --exclude='*.key' \
  --exclude='*.dump' \
  --exclude='*.enc' \
  --exclude='docs/images/' \
  "${REPO_ROOT}/" "${TARGET}:${REMOTE_DIR}/"

echo "==> Uploading approved Phase 4 metric artifacts..."
rsync -avz -e "ssh -i ${PEM_KEY} -o StrictHostKeyChecking=accept-new -o BatchMode=yes" \
  "${LOCAL_DIR}/metrics_phase4_v2/gru_forecaster.pt" \
  "${LOCAL_DIR}/metrics_phase4_v2/phase4_bundle.pkl" \
  "${TARGET}:${REMOTE_DIR}/.local/metrics_phase4_v2/"

if [[ "$MODEL_MODE" == "all" ]]; then
  echo "==> Uploading approved HDFS Transformer artifacts..."
  rsync -avz -e "ssh -i ${PEM_KEY} -o StrictHostKeyChecking=accept-new -o BatchMode=yes" \
    "${LOCAL_DIR}/hdfs/transformer_val.pt" \
    "${LOCAL_DIR}/hdfs/frozen_bundle.json" \
    "${TARGET}:${REMOTE_DIR}/.local/hdfs/"
fi

echo "==> Verifying SHA-256 hashes on remote host..."
REMOTE_CHECKSUMS="${HASH_GRU}  metrics_phase4_v2/gru_forecaster.pt
${HASH_PKL}  metrics_phase4_v2/phase4_bundle.pkl"
if [[ "$MODEL_MODE" == "all" ]]; then
  REMOTE_CHECKSUMS="${REMOTE_CHECKSUMS}
${HASH_HDFS_PT}  hdfs/transformer_val.pt
${HASH_HDFS_JSON}  hdfs/frozen_bundle.json"
fi

ssh "${SSH_OPTS[@]}" "$TARGET" "set -euo pipefail; cd ${REMOTE_DIR}/.local; sha256sum -c -" <<< "$REMOTE_CHECKSUMS"
echo "Upload and remote SHA-256 verification complete."
