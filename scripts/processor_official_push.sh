#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib_docker_images.sh
source "$SCRIPT_DIR/lib_docker_images.sh"

push_image "${OFFICIAL_PROCESSOR_IMAGE_NAME:-mineru-pdf-processor-official}" "${OFFICIAL_PROCESSOR_VERSION:-v0.3.0}"
