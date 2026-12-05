#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
mkdir -p .local/hdfs
cd .local/hdfs
curl -fsSL --retry 3 https://raw.githubusercontent.com/logpai/loghub/dd61d0952749ee7963bde24220d1be5ede023033/LICENSE -o LOGHUB-LICENSE
if [[ ! -f HDFS_v1.zip ]]; then
  curl -fLsS --retry 3 https://zenodo.org/records/8196385/files/HDFS_v1.zip?download=1 -o HDFS_v1.zip.part
  echo '76a24b4d9a6164d543fb275f89773260  HDFS_v1.zip.part' | md5sum -c -
  mv HDFS_v1.zip.part HDFS_v1.zip
fi
echo '76a24b4d9a6164d543fb275f89773260  HDFS_v1.zip' | md5sum -c -
