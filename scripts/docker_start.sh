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
docker compose -f compose.yaml up -d --no-build

echo "MinerU 服务已启动（业务回调服务 + OpenAI sidecar）"
echo "健康检查: curl http://127.0.0.1:${SERVICE_PORT:-18080}/healthz"
