#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="$PROJECT_ROOT/.env"

if [[ -f "$ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

remote_image() {
  local image_name="$1"
  local image_tag="$2"
  local prefix="${IMAGE_REPOSITORY_PREFIX:-}"
  if [[ -z "$prefix" ]]; then
    prefix="${HARBOR_URL:-}/${HARBOR_PROJECT:-}"
  fi
  prefix="${prefix%/}"
  if [[ -z "$prefix" || "$prefix" == "/" ]]; then
    echo "[ERROR] 请设置 IMAGE_REPOSITORY_PREFIX，或设置 HARBOR_URL/HARBOR_PROJECT。" >&2
    return 1
  fi
  echo "${prefix}/${image_name}:${image_tag}"
}

push_image() {
  local image_name="$1"
  local image_tag="$2"
  local local_image="${image_name}:${image_tag}"
  local remote
  remote="$(remote_image "$image_name" "$image_tag")"

  if ! docker image inspect "$local_image" >/dev/null 2>&1; then
    echo "[ERROR] 本地镜像不存在: $local_image" >&2
    return 1
  fi

  echo "[PUSH] $local_image -> $remote"
  docker tag "$local_image" "$remote"
  docker push "$remote"
}
