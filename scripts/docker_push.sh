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

HARBOR_URL="${HARBOR_URL:-harbor-operation.maas.com.cn}"
HARBOR_PROJECT="${HARBOR_PROJECT:-zskj/delivery/common/server}"
DOCKER_HARBOR_USR="${DOCKER_HARBOR_USR:-}"
DOCKER_HARBOR_PSW="${DOCKER_HARBOR_PSW:-}"
LOCAL_IMAGE="${MINERU_GPU_IMAGE_NAME:-${MINERU_IMAGE_NAME:-mineru-gpu-callback-service}:${MINERU_VERSION:-v0.2.0}}"

FULL_IMAGE="${HARBOR_URL}/${HARBOR_PROJECT}/${LOCAL_IMAGE}"

if [[ -z "$DOCKER_HARBOR_USR" || -z "$DOCKER_HARBOR_PSW" ]]; then
	echo "[ERROR] 请先在 .env 中配置 DOCKER_HARBOR_USR 和 DOCKER_HARBOR_PSW" >&2
	exit 1
fi

echo "执行..."

docker tag "${LOCAL_IMAGE}" "${FULL_IMAGE}"

echo "${DOCKER_HARBOR_PSW}" | docker login "${HARBOR_URL}" -u "${DOCKER_HARBOR_USR}" --password-stdin

docker push "${FULL_IMAGE}"

echo "完成。"
