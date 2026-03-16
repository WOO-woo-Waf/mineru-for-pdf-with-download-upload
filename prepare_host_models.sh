#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$SCRIPT_DIR/.env"

if [[ -f "$ENV_FILE" ]]; then
  set -a
  source "$ENV_FILE"
  set +a
fi

MODELS_DIR="${MINERU_HOST_MODELS_DIR:-$SCRIPT_DIR/models}"
PIP_INDEX_URL="${PIP_INDEX_URL:-https://mirrors.aliyun.com/pypi/simple}"

mkdir -p "$MODELS_DIR"

echo "[INFO] 将模型下载到宿主机目录: $MODELS_DIR"
echo "[INFO] pipeline 目录: $MODELS_DIR"

docker run --rm \
  -e PIP_INDEX_URL="$PIP_INDEX_URL" \
  -e MINERU_MODEL_SOURCE=modelscope \
  -v "$MODELS_DIR:/models" \
  docker.m.daocloud.io/library/python:3.10-slim-bookworm \
  /bin/sh -lc "set -eux; \
    python -m pip install -U pip setuptools wheel -i '$PIP_INDEX_URL' --trusted-host mirrors.aliyun.com; \
    python -m pip install 'mineru[pipeline]' -i '$PIP_INDEX_URL' --trusted-host mirrors.aliyun.com; \
    mineru-models-download -s modelscope -m 'pipeline'; \
    CACHE_DIR=\"/root/.cache/modelscope/hub/models/OpenDataLab/PDF-Extract-Kit-1.0\"; \
    test -d \"\$CACHE_DIR\"; \
    cp -a \"\$CACHE_DIR/.\" /models/; \
    ls -lah /models"

echo "[INFO] 宿主机目录校验: $MODELS_DIR"
ls -lah "$MODELS_DIR"

echo "[DONE] 模型下载完成。"
