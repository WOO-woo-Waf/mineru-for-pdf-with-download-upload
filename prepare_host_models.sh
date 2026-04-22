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
MODEL_DOWNLOAD_SOURCE="${MINERU_MODEL_DOWNLOAD_SOURCE:-modelscope}"
VL_MODEL_NAME="${MINERU_VL_MODEL_NAME:-OpenDataLab/MinerU2.5-Pro-2604-1.2B}"
MINERU_DOWNLOAD_PIP_SPEC="${MINERU_DOWNLOAD_PIP_SPEC:-mineru[pipeline]@git+https://github.com/opendatalab/MinerU.git@mineru-3.1.0-released}"
PYTHON_IMAGE="${PREPARE_MODELS_PYTHON_IMAGE:-docker.m.daocloud.io/library/python:3.10-slim-bookworm}"

mkdir -p "$MODELS_DIR"

echo "[INFO] 将模型下载到宿主机目录: $MODELS_DIR"
echo "[INFO] pipeline 目录: $MODELS_DIR/pipeline"
echo "[INFO] vlm 目录: $MODELS_DIR/vlm"
echo "[INFO] 模型源: $MODEL_DOWNLOAD_SOURCE"
echo "[INFO] VLM 模型: $VL_MODEL_NAME"

docker run --rm \
  -e PIP_INDEX_URL="$PIP_INDEX_URL" \
  -e MINERU_MODEL_DOWNLOAD_SOURCE="$MODEL_DOWNLOAD_SOURCE" \
  -e MINERU_VL_MODEL_NAME="$VL_MODEL_NAME" \
  -e MINERU_DOWNLOAD_PIP_SPEC="$MINERU_DOWNLOAD_PIP_SPEC" \
  -e HF_ENDPOINT="${HF_ENDPOINT:-}" \
  -e MODELSCOPE_API_TOKEN="${MODELSCOPE_API_TOKEN:-}" \
  -v "$MODELS_DIR:/models" \
  -v "$SCRIPT_DIR/docker/download_models.py:/tmp/download_models.py:ro" \
  "$PYTHON_IMAGE" \
  /bin/sh -lc "set -eux; \
    python -m pip install -U pip setuptools wheel -i '$PIP_INDEX_URL' --trusted-host mirrors.aliyun.com; \
    python -m pip install \"\$MINERU_DOWNLOAD_PIP_SPEC\" huggingface_hub modelscope -i '$PIP_INDEX_URL' --trusted-host mirrors.aliyun.com; \
    python /tmp/download_models.py --models-root /models --source '$MODEL_DOWNLOAD_SOURCE' --vl-model-name '$VL_MODEL_NAME'; \
    ls -lah /models; \
    ls -lah /models/pipeline || true; \
    ls -lah /models/vlm || true"

echo "[INFO] 宿主机目录校验: $MODELS_DIR"
find "$MODELS_DIR" -maxdepth 2 | sort

echo "[DONE] 模型下载完成。"
