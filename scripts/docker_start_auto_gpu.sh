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

if ! command -v nvidia-smi >/dev/null 2>&1; then
  echo "[ERROR] 未找到 nvidia-smi，无法自动分配 GPU。" >&2
  exit 1
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "[ERROR] 未找到 docker。" >&2
  exit 1
fi

cd "$PROJECT_ROOT"

INSTANCE_COUNT="${INSTANCE_COUNT:-1}"
BASE_PORT="${SERVICE_PORT:-18080}"
MIN_FREE_MEM_MB="${MIN_FREE_MEM_MB:-10000}"
MAX_GPU_UTIL="${MAX_GPU_UTIL:-30}"
PROJECT_PREFIX="${PROJECT_PREFIX:-mineru-gpu}"
CONTAINER_BASENAME="${MINERU_GPU_CONTAINER_BASENAME:-${MINERU_CONTAINER_BASENAME:-mineru-gpu-callback-service}-${MINERU_VERSION:-v0.2.0}}"

# 获取 GPU 列表: index,total,used,util
mapfile -t GPU_LINES < <(nvidia-smi --query-gpu=index,memory.total,memory.used,utilization.gpu --format=csv,noheader,nounits)

if [[ ${#GPU_LINES[@]} -eq 0 ]]; then
  echo "[ERROR] 没有检测到可用 GPU。" >&2
  exit 1
fi

FREE_GPU_IDS=()
for line in "${GPU_LINES[@]}"; do
  idx="$(echo "$line" | awk -F',' '{gsub(/ /, "", $1); print $1}')"
  total="$(echo "$line" | awk -F',' '{gsub(/ /, "", $2); print $2}')"
  used="$(echo "$line" | awk -F',' '{gsub(/ /, "", $3); print $3}')"
  util="$(echo "$line" | awk -F',' '{gsub(/ /, "", $4); print $4}')"

  free=$((total - used))
  if [[ "$free" -ge "$MIN_FREE_MEM_MB" && "$util" -le "$MAX_GPU_UTIL" ]]; then
    FREE_GPU_IDS+=("$idx")
  fi
done

if [[ ${#FREE_GPU_IDS[@]} -eq 0 ]]; then
  echo "[ERROR] 当前没有满足条件的空闲 GPU。" >&2
  echo "[INFO] 你可以降低门限: MIN_FREE_MEM_MB 或 MAX_GPU_UTIL。" >&2
  exit 1
fi

if [[ "$INSTANCE_COUNT" -gt "${#FREE_GPU_IDS[@]}" ]]; then
  echo "[WARN] 可用 GPU 数不足，实例数从 $INSTANCE_COUNT 调整为 ${#FREE_GPU_IDS[@]}" >&2
  INSTANCE_COUNT="${#FREE_GPU_IDS[@]}"
fi

echo "[INFO] 空闲 GPU: ${FREE_GPU_IDS[*]}"

for ((i=0; i<INSTANCE_COUNT; i++)); do
  gpu_id="${FREE_GPU_IDS[$i]}"
  port=$((BASE_PORT + i))
  project="${PROJECT_PREFIX}-${gpu_id}"
  container_name="${CONTAINER_BASENAME}-g${gpu_id}"

  echo "[START] instance=$i gpu=$gpu_id port=$port project=$project"

  GPU_ID="$gpu_id" \
  SERVICE_PORT="$port" \
  MINERU_CONTAINER_BASENAME="$container_name" \
  COMPOSE_PROJECT_NAME="$project" \
  docker compose -f compose.yaml up -d

done

echo "[DONE] 已启动 $INSTANCE_COUNT 组实例（每组包含回调服务和 openai sidecar）。"
echo "[TIP] 查看实例: docker ps --format 'table {{.Names}}\t{{.Ports}}\t{{.Status}}' | grep ${CONTAINER_BASENAME}"
