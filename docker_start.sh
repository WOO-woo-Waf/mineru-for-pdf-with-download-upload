#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$SCRIPT_DIR/.env"

if [[ -f "$ENV_FILE" ]]; then
  set -a
  source "$ENV_FILE"
  set +a
fi

cd "$SCRIPT_DIR"
docker compose -f compose.yaml up -d --no-build

echo "MinerU 服务已启动（业务回调服务 + OpenAI sidecar）"
echo "健康检查: curl http://127.0.0.1:${SERVICE_PORT:-18080}/healthz"
