#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="$PROJECT_ROOT/.env"

if [[ -f "$ENV_FILE" ]]; then
  set -a
  source "$ENV_FILE"
  set +a
fi

cd "$PROJECT_ROOT"

declare -a CANDIDATES=()

# 1) 优先使用 .env 里显式指定的 BASE_IMAGE
if [[ -n "${BASE_IMAGE:-}" ]]; then
  CANDIDATES+=("${BASE_IMAGE}")
fi

# 2) 如果本机已有 CPU 镜像，优先复用，避免外网拉取失败
if docker image inspect mineru-pipeline-cpu:latest >/dev/null 2>&1; then
  CANDIDATES+=("mineru-pipeline-cpu:latest")
fi

# 3) 远端回退源（按可用性依次尝试）
CANDIDATES+=(
  "registry.cn-hangzhou.aliyuncs.com/dockerhub/library/python:3.10-slim-bookworm"
  "docker.m.daocloud.io/library/python:3.10-slim-bookworm"
  "python:3.10-slim-bookworm"
)

# 去重
declare -A SEEN=()
declare -a UNIQUE=()
for img in "${CANDIDATES[@]}"; do
  if [[ -z "${SEEN[$img]+x}" ]]; then
    UNIQUE+=("$img")
    SEEN[$img]=1
  fi
done

echo "将依次尝试以下 BASE_IMAGE:"
for img in "${UNIQUE[@]}"; do
  echo "- $img"
done

for img in "${UNIQUE[@]}"; do
  echo "[build] 尝试 BASE_IMAGE=$img"
  if BASE_IMAGE="$img" docker compose -f compose.yaml build; then
    echo "GPU 镜像构建完成（BASE_IMAGE=$img）"
    exit 0
  fi
  echo "[build] 失败，切换下一个源..."
done

echo "所有 BASE_IMAGE 均构建失败，请检查网络/镜像源可达性。" >&2
exit 1
