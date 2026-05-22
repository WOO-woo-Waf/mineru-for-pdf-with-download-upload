#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib_docker_images.sh
source "$SCRIPT_DIR/lib_docker_images.sh"

cd "$PROJECT_ROOT"

ASCEND_BASE_IMAGE="${MINERU_ASCEND_BASE_IMAGE:-mineru:npu-vllm-latest}"
NPU_DOCKERFILE_PATH="${NPU_DOCKERFILE_PATH:-./temp/mineru-npu.Dockerfile}"
NPU_DOCKERFILE_URL="${NPU_DOCKERFILE_URL:-https://gcore.jsdelivr.net/gh/opendatalab/MinerU@master/docker/china/npu.Dockerfile}"
BUILD_NETWORK="${BUILD_NETWORK:-host}"

mkdir -p "$(dirname "$NPU_DOCKERFILE_PATH")"

if [[ ! -f "$NPU_DOCKERFILE_PATH" ]]; then
  if ! command -v curl >/dev/null 2>&1; then
    echo "[ERROR] 未找到 curl，且本地不存在 $NPU_DOCKERFILE_PATH" >&2
    exit 1
  fi
  echo "[STEP] 下载 MinerU 官方 Ascend Dockerfile: $NPU_DOCKERFILE_URL"
  curl -L "$NPU_DOCKERFILE_URL" -o "$NPU_DOCKERFILE_PATH"
else
  echo "[INFO] 使用已有官方 Ascend Dockerfile: $NPU_DOCKERFILE_PATH"
fi

if ! docker image inspect "$ASCEND_BASE_IMAGE" >/dev/null 2>&1; then
  echo "[STEP] 构建 MinerU 官方 Ascend 基础镜像: $ASCEND_BASE_IMAGE"
  docker build \
    --network "$BUILD_NETWORK" \
    -t "$ASCEND_BASE_IMAGE" \
    -f "$NPU_DOCKERFILE_PATH" \
    .
else
  echo "[INFO] 已存在 MinerU 官方 Ascend 基础镜像: $ASCEND_BASE_IMAGE"
fi

echo "[STEP] 构建业务容器 + 昇腾处理容器"
docker compose -f compose.ascend-stack.yaml build
