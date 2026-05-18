#!/usr/bin/env bash
set -euo pipefail

PYTHON_BIN="${PYTHON_BIN:-python3}"
MODEL_ROOT="${MODEL_ROOT:-/mnt/data2/delivery/models/mineru}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
WORK_DIR="${WORK_DIR:-$PROJECT_ROOT}"
VENV_DIR="${VENV_DIR:-$WORK_DIR/.venv}"
PIP_INDEX_URL="${PIP_INDEX_URL:-https://mirrors.aliyun.com/pypi/simple}"
TRUSTED_HOST="${TRUSTED_HOST:-mirrors.aliyun.com}"
MODEL_DOWNLOAD_SOURCE="${MINERU_MODEL_DOWNLOAD_SOURCE:-modelscope}"
VL_MODEL_NAME="${MINERU_VL_MODEL_NAME:-OpenDataLab/MinerU2.5-Pro-2604-1.2B}"
DOWNLOAD_SCRIPT_PATH="${DOWNLOAD_SCRIPT_PATH:-$WORK_DIR/docker/download_models.py}"
MINERU_DOWNLOAD_PIP_SPEC="${MINERU_DOWNLOAD_PIP_SPEC:-mineru[pipeline]@git+https://github.com/opendatalab/MinerU.git@mineru-3.1.0-released}"

echo "[INFO] 使用 Python: $PYTHON_BIN"
"$PYTHON_BIN" --version

"$PYTHON_BIN" - <<'PY'
import sys

if sys.version_info < (3, 10):
    raise SystemExit("Python 版本过低，需要 >= 3.10")

print("[INFO] Python 版本检查通过")
PY

mkdir -p "$MODEL_ROOT/pipeline" "$MODEL_ROOT/vlm"
mkdir -p "$WORK_DIR"

if ! "$PYTHON_BIN" -m venv "$VENV_DIR"; then
  echo "[ERROR] 创建虚拟环境失败。"
  echo "[HINT] Ubuntu 或 Debian 可先执行: sudo apt-get update && sudo apt-get install -y python3-venv"
  exit 1
fi

# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"

echo "[INFO] 虚拟环境路径: $VENV_DIR"
echo "[INFO] 虚拟环境 Python: $(command -v python)"
python --version

python -m pip install -U pip setuptools wheel \
  -i "$PIP_INDEX_URL" \
  --trusted-host "$TRUSTED_HOST"

python -m pip install "$MINERU_DOWNLOAD_PIP_SPEC" huggingface_hub modelscope \
  -i "$PIP_INDEX_URL" \
  --trusted-host "$TRUSTED_HOST"

echo "[INFO] 开始下载模型到: $MODEL_ROOT"
python "$DOWNLOAD_SCRIPT_PATH" \
  --models-root "$MODEL_ROOT" \
  --source "$MODEL_DOWNLOAD_SOURCE" \
  --vl-model-name "$VL_MODEL_NAME"

echo "[INFO] 下载完成，目录结构如下:"
find "$MODEL_ROOT" -maxdepth 3 | sort
