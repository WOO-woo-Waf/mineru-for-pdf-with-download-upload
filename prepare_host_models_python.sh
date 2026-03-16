#!/usr/bin/env bash
set -euo pipefail

PYTHON_BIN="${PYTHON_BIN:-python3}"
MODEL_ROOT="${MODEL_ROOT:-/mnt/data2/delivery/models/mineru}"
WORK_DIR="${WORK_DIR:-$PWD}"
VENV_DIR="${VENV_DIR:-$WORK_DIR/.venv}"
CONFIG_PATH="${CONFIG_PATH:-$WORK_DIR/mineru.json}"
PIP_INDEX_URL="${PIP_INDEX_URL:-https://mirrors.aliyun.com/pypi/simple}"
MODEL_TYPE="${MODEL_TYPE:-pipeline}"
TRUSTED_HOST="${TRUSTED_HOST:-mirrors.aliyun.com}"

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

python -m pip install "mineru[pipeline]" \
  -i "$PIP_INDEX_URL" \
  --trusted-host "$TRUSTED_HOST"

cat > "$CONFIG_PATH" <<EOF
{
  "models-dir": {
    "pipeline": "$MODEL_ROOT/pipeline",
    "vlm": "$MODEL_ROOT/vlm"
  },
  "config_version": "1.3.0"
}
EOF

export MINERU_MODEL_SOURCE=modelscope
export MINERU_TOOLS_CONFIG_JSON="$CONFIG_PATH"

echo "[INFO] 开始下载模型到: $MODEL_ROOT"
mineru-models-download -s modelscope -m "$MODEL_TYPE"

echo "[INFO] 下载完成，目录结构如下:"
find "$MODEL_ROOT" -maxdepth 3 | sort