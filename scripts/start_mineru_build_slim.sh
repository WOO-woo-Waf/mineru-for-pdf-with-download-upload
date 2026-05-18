#!/usr/bin/env bash
set -euo pipefail

cd /data/app/MinerU/mineru2.5-pro-v0.2.0

get_env() {
  sed -n "s/^$1=//p" .env | head -n 1
}

MINERU_IMAGE_NAME="$(get_env MINERU_IMAGE_NAME)"
MINERU_VERSION="$(get_env MINERU_VERSION)"
PIP_INDEX_URL="$(get_env PIP_INDEX_URL)"
MINERU_EXTRAS="$(get_env MINERU_EXTRAS)"
MINERU_MODEL_TYPE="$(get_env MINERU_MODEL_TYPE)"
MINERU_PIP_SPEC="$(get_env MINERU_PIP_SPEC)"
MINERU_MODEL_DOWNLOAD_SOURCE="$(get_env MINERU_MODEL_DOWNLOAD_SOURCE)"
ENABLE_CUDA_TORCH="$(get_env ENABLE_CUDA_TORCH)"
TORCH_INDEX_URL="$(get_env TORCH_INDEX_URL)"
DOWNLOAD_MODELS_AT_BUILD="$(get_env DOWNLOAD_MODELS_AT_BUILD)"
DOWNLOAD_PIPELINE_MODELS_AT_BUILD="$(get_env DOWNLOAD_PIPELINE_MODELS_AT_BUILD)"

LOG_FILE=/data/app/MinerU/mineru2.5-pro-v0.2.0/build-v0.2.0-slim.log

{
  echo "[INFO] build start: $(date '+%F %T %Z')"
  echo "[INFO] image tag: ${MINERU_IMAGE_NAME}:${MINERU_VERSION}"
  echo "[INFO] forced BASE_IMAGE=python:3.10-slim-bookworm"
  printf '%s\n' 'k9@L#v$2w%Q8z^T*4e&6p)1r]5{F+7G' | sudo -S docker build \
    --network host \
    --build-arg BASE_IMAGE="python:3.10-slim-bookworm" \
    --build-arg PIP_INDEX_URL="${PIP_INDEX_URL}" \
    --build-arg MINERU_EXTRAS="${MINERU_EXTRAS}" \
    --build-arg MINERU_MODEL_TYPE="${MINERU_MODEL_TYPE}" \
    --build-arg MINERU_PIP_SPEC="${MINERU_PIP_SPEC}" \
    --build-arg MINERU_MODEL_DOWNLOAD_SOURCE="${MINERU_MODEL_DOWNLOAD_SOURCE}" \
    --build-arg ENABLE_CUDA_TORCH="${ENABLE_CUDA_TORCH}" \
    --build-arg TORCH_INDEX_URL="${TORCH_INDEX_URL}" \
    --build-arg DOWNLOAD_MODELS_AT_BUILD="${DOWNLOAD_MODELS_AT_BUILD}" \
    --build-arg DOWNLOAD_PIPELINE_MODELS_AT_BUILD="${DOWNLOAD_PIPELINE_MODELS_AT_BUILD}" \
    -t "${MINERU_IMAGE_NAME}:${MINERU_VERSION}" \
    -f docker/Dockerfile .
  echo "[INFO] build finished: $(date '+%F %T %Z')"
} > "${LOG_FILE}" 2>&1
