#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

bash "$SCRIPT_DIR/business_push.sh"
bash "$SCRIPT_DIR/processor_official_push.sh"
bash "$SCRIPT_DIR/processor_ascend_push.sh"
