#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

MODELS_DIR=""
MODEL_SOURCE="${MINERU_MODEL_DOWNLOAD_SOURCE:-modelscope}"
VL_MODEL_NAME="${MINERU_VL_MODEL_NAME:-OpenDataLab/MinerU2.5-Pro-2604-1.2B}"
PIP_INDEX_URL="${PIP_INDEX_URL:-https://mirrors.aliyun.com/pypi/simple}"
PYTHON_IMAGE="${PREPARE_MODELS_PYTHON_IMAGE:-registry.cn-hangzhou.aliyuncs.com/dockerhub/library/python:3.10-slim-bookworm}"
MINERU_DOWNLOAD_PIP_SPEC="${MINERU_DOWNLOAD_PIP_SPEC:-mineru[pipeline]@git+https://github.com/opendatalab/MinerU.git@mineru-3.1.0-released}"
FORCE=0
SKIP_PIPELINE=0
SKIP_VLM=0

usage() {
  cat <<'EOF'
Usage:
  bash scripts/download_mineru_models_cn.sh --models-dir /data/mineru/models [options]

Options:
  --models-dir PATH      Required. Host directory where MinerU models will be stored.
  --source NAME          Model source. Default: modelscope
  --vl-model-name NAME   VLM repo id. Default: OpenDataLab/MinerU2.5-Pro-2604-1.2B
  --python-image IMAGE   Python base image used for downloading. Default: China mirror python:3.10-slim-bookworm
  --pip-index-url URL    pip mirror. Default: Aliyun mirror
  --force                Re-download even if target directory is already populated
  --skip-pipeline        Skip pipeline model
  --skip-vlm             Skip VLM model
  --help                 Show this message

Examples:
  bash scripts/download_mineru_models_cn.sh --models-dir /mnt/data/mineru/models
  bash scripts/download_mineru_models_cn.sh --models-dir /mnt/data/mineru/models --skip-pipeline
  bash scripts/download_mineru_models_cn.sh --models-dir /mnt/data/mineru/models --force
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --models-dir)
      MODELS_DIR="${2:-}"
      shift 2
      ;;
    --source)
      MODEL_SOURCE="${2:-}"
      shift 2
      ;;
    --vl-model-name)
      VL_MODEL_NAME="${2:-}"
      shift 2
      ;;
    --python-image)
      PYTHON_IMAGE="${2:-}"
      shift 2
      ;;
    --pip-index-url)
      PIP_INDEX_URL="${2:-}"
      shift 2
      ;;
    --force)
      FORCE=1
      shift
      ;;
    --skip-pipeline)
      SKIP_PIPELINE=1
      shift
      ;;
    --skip-vlm)
      SKIP_VLM=1
      shift
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    *)
      echo "[ERROR] Unknown argument: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ -z "$MODELS_DIR" ]]; then
  echo "[ERROR] --models-dir is required" >&2
  usage >&2
  exit 1
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "[ERROR] docker not found. Install Docker first." >&2
  exit 1
fi

MODELS_DIR="$(realpath -m "$MODELS_DIR")"
CACHE_ROOT="${MODELS_CACHE_ROOT:-$MODELS_DIR/.cache}"
HF_CACHE_DIR="${HF_HOME:-$CACHE_ROOT/huggingface}"
MODELSCOPE_CACHE_DIR="${MODELSCOPE_CACHE:-$CACHE_ROOT/modelscope}"

mkdir -p "$MODELS_DIR" "$MODELS_DIR/pipeline" "$MODELS_DIR/vlm" "$HF_CACHE_DIR" "$MODELSCOPE_CACHE_DIR"

DOWNLOAD_ARGS=()
if [[ "$FORCE" == "1" ]]; then
  DOWNLOAD_ARGS+=(--force)
fi
if [[ "$SKIP_PIPELINE" == "1" ]]; then
  DOWNLOAD_ARGS+=(--skip-pipeline)
fi
if [[ "$SKIP_VLM" == "1" ]]; then
  DOWNLOAD_ARGS+=(--skip-vlm)
fi

echo "[INFO] models dir: $MODELS_DIR"
echo "[INFO] source: $MODEL_SOURCE"
echo "[INFO] vlm model: $VL_MODEL_NAME"
echo "[INFO] python image: $PYTHON_IMAGE"
echo "[INFO] pip mirror: $PIP_INDEX_URL"
echo "[INFO] huggingface cache: $HF_CACHE_DIR"
echo "[INFO] modelscope cache: $MODELSCOPE_CACHE_DIR"
echo "[INFO] extra args: ${DOWNLOAD_ARGS[*]:-(none)}"

docker run --rm \
  -e PIP_INDEX_URL="$PIP_INDEX_URL" \
  -e MINERU_MODEL_DOWNLOAD_SOURCE="$MODEL_SOURCE" \
  -e MINERU_VL_MODEL_NAME="$VL_MODEL_NAME" \
  -e MINERU_DOWNLOAD_PIP_SPEC="$MINERU_DOWNLOAD_PIP_SPEC" \
  -e HF_ENDPOINT="${HF_ENDPOINT:-}" \
  -e HF_HOME=/cache/huggingface \
  -e HUGGINGFACE_HUB_CACHE=/cache/huggingface/hub \
  -e MODELSCOPE_API_TOKEN="${MODELSCOPE_API_TOKEN:-}" \
  -e MODELSCOPE_CACHE=/cache/modelscope \
  -v "$MODELS_DIR:/models" \
  -v "$HF_CACHE_DIR:/cache/huggingface" \
  -v "$MODELSCOPE_CACHE_DIR:/cache/modelscope" \
  -v "$PROJECT_ROOT/docker/download_models.py:/tmp/download_models.py:ro" \
  "$PYTHON_IMAGE" \
  /bin/sh -lc "set -eux; \
    python -m pip install -U pip setuptools wheel -i '$PIP_INDEX_URL' --trusted-host mirrors.aliyun.com; \
    python -m pip install \"\$MINERU_DOWNLOAD_PIP_SPEC\" huggingface_hub modelscope -i '$PIP_INDEX_URL' --trusted-host mirrors.aliyun.com; \
    python /tmp/download_models.py --models-root /models --source '$MODEL_SOURCE' --vl-model-name '$VL_MODEL_NAME' ${DOWNLOAD_ARGS[*]-}; \
    test -f /models/download-manifest.json; \
    cat /models/download-manifest.json"

echo "[INFO] model directory tree:"
find "$MODELS_DIR" -maxdepth 3 | sort

echo "[DONE] model download completed"
