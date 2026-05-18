#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib_docker_images.sh
source "$SCRIPT_DIR/lib_docker_images.sh"

cd "$PROJECT_ROOT"
docker compose -f compose.processor-ascend.yaml up -d --no-build

echo "昇腾 PDF 处理器已启动: http://127.0.0.1:${ASCEND_PROCESSOR_PORT:-18082}/healthz"
