#!/usr/bin/env bash
set -euo pipefail

ASSET_ROOT="${1:-$(pwd)}"
IMAGES_DIR="$ASSET_ROOT/images"
FILES_DIR="$ASSET_ROOT/files"

if ! command -v docker >/dev/null 2>&1; then
  echo "[ERROR] 未找到 docker，请先在服务器安装 Docker。" >&2
  exit 1
fi

if [[ ! -d "$IMAGES_DIR" ]]; then
  echo "[ERROR] 镜像目录不存在: $IMAGES_DIR" >&2
  exit 1
fi

if [[ -f "$ASSET_ROOT/SHA256SUMS" ]] && command -v sha256sum >/dev/null 2>&1; then
  echo "[STEP] 校验交付包文件 SHA256"
  (cd "$ASSET_ROOT" && sha256sum -c SHA256SUMS)
fi

echo "[STEP] 加载镜像 tar"
shopt -s nullglob
image_files=("$IMAGES_DIR"/*.tar)
if [[ ${#image_files[@]} -eq 0 ]]; then
  echo "[ERROR] 未找到镜像 tar: $IMAGES_DIR/*.tar" >&2
  exit 1
fi
for image_tar in "${image_files[@]}"; do
  echo "[LOAD] $image_tar"
  docker load -i "$image_tar"
done

echo "[STEP] 准备部署文件"
if [[ -d "$FILES_DIR" ]]; then
  cp -f "$FILES_DIR"/compose*.yaml .
  cp -f "$FILES_DIR"/README.md . 2>/dev/null || true
  cp -f "$FILES_DIR"/CUSTOMER_README.md . 2>/dev/null || true
  cp -f "$FILES_DIR"/test_ascend_stack.py . 2>/dev/null || true
  cp -f "$FILES_DIR"/ascend_stack_start.sh . 2>/dev/null || true
  cp -f "$FILES_DIR"/ascend_stack_stop.sh . 2>/dev/null || true
  if [[ ! -f .env && -f "$FILES_DIR/.env.example" ]]; then
    cp "$FILES_DIR/.env.example" .env
    echo "[INFO] 已生成 .env，请先编辑存储、模型路径和 Ascend 卡号配置。"
  fi
fi

echo
echo "[DONE] 镜像已加载。下一步："
echo "  1. 编辑 .env"
echo "  2. 启动: docker compose -f compose.ascend-stack.yaml up -d --no-build"
echo "  3. 检查: curl http://127.0.0.1:18080/healthz && curl http://127.0.0.1:18082/healthz"
