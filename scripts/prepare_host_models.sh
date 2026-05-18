#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="$PROJECT_ROOT/.env"

if [[ -f "$ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

MODELS_DIR="${MINERU_HOST_MODELS_DIR:-$PROJECT_ROOT/models}"

exec bash "$SCRIPT_DIR/download_mineru_models_cn.sh" \
  --models-dir "$MODELS_DIR" \
  --source "${MINERU_MODEL_DOWNLOAD_SOURCE:-modelscope}" \
  --vl-model-name "${MINERU_VL_MODEL_NAME:-OpenDataLab/MinerU2.5-Pro-2604-1.2B}" \
  --python-image "${PREPARE_MODELS_PYTHON_IMAGE:-registry.cn-hangzhou.aliyuncs.com/dockerhub/library/python:3.10-slim-bookworm}" \
  --pip-index-url "${PIP_INDEX_URL:-https://mirrors.aliyun.com/pypi/simple}" \
  "$@"
