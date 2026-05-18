#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib_docker_images.sh
source "$SCRIPT_DIR/lib_docker_images.sh"

cd "$PROJECT_ROOT"
docker compose -f compose.processor-official.yaml build
