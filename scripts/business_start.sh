#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib_docker_images.sh
source "$SCRIPT_DIR/lib_docker_images.sh"

cd "$PROJECT_ROOT"
docker compose -f compose.yaml up -d --no-build

echo "业务服务已启动: http://127.0.0.1:${SERVICE_PORT:-18080}/healthz"
