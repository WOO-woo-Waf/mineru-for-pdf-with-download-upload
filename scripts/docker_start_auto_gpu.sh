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

if ! command -v docker >/dev/null 2>&1; then
  echo "[ERROR] 未找到 docker。" >&2
  exit 1
fi

cd "$PROJECT_ROOT"

INSTANCE_COUNT="${INSTANCE_COUNT:-1}"
BASE_PORT="${SERVICE_PORT:-18080}"
PROJECT_PREFIX="${PROJECT_PREFIX:-mineru-pdf}"
CONTAINER_BASENAME="${MINERU_CONTAINER_BASENAME:-mineru-pdf-callback-service}-${MINERU_VERSION:-v0.3.0}"

echo "[INFO] 当前业务服务不再占用 GPU；此脚本仅按端口启动多个业务实例。"

for ((i=0; i<INSTANCE_COUNT; i++)); do
  port=$((BASE_PORT + i))
  project="${PROJECT_PREFIX}-${i}"
  container_name="${CONTAINER_BASENAME}-${i}"

  echo "[START] instance=$i port=$port project=$project container=$container_name"

  SERVICE_PORT="$port" \
  MINERU_CONTAINER_BASENAME="$container_name" \
  COMPOSE_PROJECT_NAME="$project" \
  docker compose -f compose.yaml up -d
done

echo "[DONE] 已启动 $INSTANCE_COUNT 个业务实例。"
echo "[TIP] 查看实例: docker ps --format 'table {{.Names}}\t{{.Ports}}\t{{.Status}}' | grep ${CONTAINER_BASENAME}"
