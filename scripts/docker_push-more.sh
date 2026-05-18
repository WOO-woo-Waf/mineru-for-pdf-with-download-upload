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

LOCAL_IMAGE="${MINERU_GPU_IMAGE_NAME:-${MINERU_IMAGE_NAME:-mineru-gpu-callback-service}:${MINERU_VERSION:-v0.2.0}}"
NAMESPACE="${DOCKERHUB_NAMESPACE:-}"
REPO="${DOCKERHUB_REPO:-${MINERU_IMAGE_NAME:-mineru-gpu-callback-service}}"
TAG="${DOCKERHUB_TAG:-${MINERU_VERSION:-v0.2.0}}"

if [[ -z "$NAMESPACE" ]]; then
  echo "[ERROR] 请先设置 DOCKERHUB_NAMESPACE（Docker Hub 用户名或组织名）。" >&2
  exit 1
fi

REMOTE_IMAGE="${NAMESPACE}/${REPO}:${TAG}"

echo "[INFO] 本地镜像: $LOCAL_IMAGE"
echo "[INFO] 目标镜像: $REMOTE_IMAGE"

if ! docker image inspect "$LOCAL_IMAGE" >/dev/null 2>&1; then
  echo "[ERROR] 本地镜像不存在，请先执行: bash scripts/docker_build.sh" >&2
  exit 1
fi

echo "[STEP] 建议先登录 Docker Hub: docker login"

docker tag "$LOCAL_IMAGE" "$REMOTE_IMAGE"
docker push "$REMOTE_IMAGE"

echo "[DONE] 推送完成: $REMOTE_IMAGE"
