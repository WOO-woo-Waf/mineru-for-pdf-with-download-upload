#!/usr/bin/env bash
set -euo pipefail

TARGET_DIR=""
PYTHON_BIN="${PYTHON_BIN:-python3}"
VENV_DIR="${VENV_DIR:-.venv-modelscope-mineru}"
PIP_INDEX_URL="${PIP_INDEX_URL:-https://mirrors.aliyun.com/pypi/simple}"
TRUSTED_HOST="${TRUSTED_HOST:-mirrors.aliyun.com}"
MODEL_ID="${MODEL_ID:-OpenDataLab/MinerU2.5-Pro-2604-1.2B}"
MODELSCOPE_CACHE_DIR="${MODELSCOPE_CACHE_DIR:-}"

usage() {
  cat <<'EOF'
Usage:
  bash scripts/download_mineru_vlm_modelscope_only.sh --target-dir /path/to/save/model

Options:
  --target-dir PATH         Required. Final model directory.
  --python-bin BIN          Python binary. Default: python3
  --venv-dir PATH           Virtualenv directory. Default: .venv-modelscope-mineru
  --pip-index-url URL       pip mirror URL. Default: aliyun mirror
  --trusted-host HOST       pip trusted host. Default: mirrors.aliyun.com
  --model-id ID             ModelScope model id. Default: OpenDataLab/MinerU2.5-Pro-2604-1.2B
  --modelscope-cache PATH   Optional ModelScope cache directory
  --help                    Show help

Example:
  bash scripts/download_mineru_vlm_modelscope_only.sh --target-dir /data/models/MinerU2.5-Pro-2604-1.2B
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target-dir)
      TARGET_DIR="${2:-}"
      shift 2
      ;;
    --python-bin)
      PYTHON_BIN="${2:-}"
      shift 2
      ;;
    --venv-dir)
      VENV_DIR="${2:-}"
      shift 2
      ;;
    --pip-index-url)
      PIP_INDEX_URL="${2:-}"
      shift 2
      ;;
    --trusted-host)
      TRUSTED_HOST="${2:-}"
      shift 2
      ;;
    --model-id)
      MODEL_ID="${2:-}"
      shift 2
      ;;
    --modelscope-cache)
      MODELSCOPE_CACHE_DIR="${2:-}"
      shift 2
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    *)
      echo "[ERROR] Unknown arg: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ -z "$TARGET_DIR" ]]; then
  echo "[ERROR] --target-dir is required" >&2
  usage >&2
  exit 1
fi

mkdir -p "$TARGET_DIR"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "[ERROR] python not found: $PYTHON_BIN" >&2
  exit 1
fi

"$PYTHON_BIN" - <<'PY'
import sys
if sys.version_info < (3, 9):
    raise SystemExit("Python >= 3.9 is required")
print("[INFO] Python version OK")
PY

if [[ ! -d "$VENV_DIR" ]]; then
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"

python -m pip install -U pip setuptools wheel \
  -i "$PIP_INDEX_URL" \
  --trusted-host "$TRUSTED_HOST"

python -m pip install -U modelscope \
  -i "$PIP_INDEX_URL" \
  --trusted-host "$TRUSTED_HOST"

export TARGET_DIR
export MODEL_ID
if [[ -n "$MODELSCOPE_CACHE_DIR" ]]; then
  mkdir -p "$MODELSCOPE_CACHE_DIR"
  export MODELSCOPE_CACHE="$MODELSCOPE_CACHE_DIR"
fi

python - <<'PY'
import os
from modelscope.hub.snapshot_download import snapshot_download

target_dir = os.environ["TARGET_DIR"]
model_id = os.environ["MODEL_ID"]

print(f"[INFO] Start downloading: {model_id}")
print(f"[INFO] Target dir: {target_dir}")
if os.getenv("MODELSCOPE_CACHE"):
    print(f"[INFO] MODELSCOPE_CACHE: {os.environ['MODELSCOPE_CACHE']}")

path = snapshot_download(
    model_id=model_id,
    local_dir=target_dir,
    local_files_only=False,
)
print(f"[DONE] Downloaded to: {path}")
PY

echo "[INFO] Final files:"
find "$TARGET_DIR" -maxdepth 2 | sort
