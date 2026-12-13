#!/usr/bin/env bash
set -euo pipefail

# Idempotent installer for Ubuntu Server 24.04 LTS (x86_64) on AWS EC2.
if [[ "$(uname -m)" != "x86_64" ]]; then
  echo "ERROR: Unsupported architecture $(uname -m). Expected x86_64." >&2
  exit 1
fi

MEM_KB=$(awk '/MemTotal/ {print $2}' /proc/meminfo)
if (( MEM_KB < 7000000 )); then
  echo "WARNING: Detected $((MEM_KB / 1024)) MB RAM; 16 GB (4 vCPU) is recommended for full ML + Compose." >&2
fi

AVAIL_KB=$(df -Pk "$HOME" | awk 'NR==2 {print $4}')
if (( AVAIL_KB < 20000000 )); then
  echo "WARNING: Less than 20 GB free disk in $HOME; 60 GB encrypted EBS is recommended." >&2
fi

sudo apt-get update -y
sudo apt-get install -y ca-certificates curl gnupg git openssl python3 rsync jq

if ! command -v docker >/dev/null 2>&1; then
  sudo install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  sudo chmod a+r /etc/apt/keyrings/docker.gpg
  . /etc/os-release
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" | \
    sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update -y
  sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

sudo systemctl enable --now docker
sudo usermod -aG docker "$USER" || true

APP_DIR="${HOME}/SRE_INT"
mkdir -p "${APP_DIR}/.local/hdfs" "${APP_DIR}/.local/metrics_phase4_v2" \
         "${APP_DIR}/.local/erasures" "${APP_DIR}/.local/erasure-replica" \
         "${APP_DIR}/.local/collector-live" "${APP_DIR}/.local/backups"
chmod 700 "${APP_DIR}/.local" "${APP_DIR}/.local/erasures" "${APP_DIR}/.local/erasure-replica" "${APP_DIR}/.local/backups"

echo "AWS EC2 host preparation complete in ${APP_DIR}."
echo "If docker group was just added, reconnect your SSH session before running deploy/aws/start.sh."
