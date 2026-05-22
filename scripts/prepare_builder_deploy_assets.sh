#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

ENV_FILE="${ENV_FILE:-$PROJECT_ROOT/.env}"
OUTPUT_DIR="${OUTPUT_DIR:-$PROJECT_ROOT/deploy-assets}"
PLATFORM="${PLATFORM:-linux/arm64}"
INCLUDE_OFFICIAL_PROCESSOR="${INCLUDE_OFFICIAL_PROCESSOR:-0}"
SKIP_ASCEND_BASE_BUILD="${SKIP_ASCEND_BASE_BUILD:-0}"
USE_HOST_NETWORK="${USE_HOST_NETWORK:-0}"

if [[ -f "$ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
fi

BUSINESS_IMAGE_NAME="${MINERU_IMAGE_NAME:-mineru-pdf-callback-service}"
BUSINESS_VERSION="${MINERU_VERSION:-v0.3.0}"
ASCEND_PROCESSOR_IMAGE_NAME="${ASCEND_PROCESSOR_IMAGE_NAME:-mineru-pdf-processor-ascend}"
ASCEND_PROCESSOR_VERSION="${ASCEND_PROCESSOR_VERSION:-v0.3.0}"
ASCEND_BASE_IMAGE="${MINERU_ASCEND_BASE_IMAGE:-mineru:npu-vllm-latest}"
BASE_IMAGE="${BASE_IMAGE:-python:3.10-slim-bookworm}"
PIP_INDEX_URL="${PIP_INDEX_URL:-https://mirrors.aliyun.com/pypi/simple}"

OFFICIAL_PROCESSOR_IMAGE_NAME="${OFFICIAL_PROCESSOR_IMAGE_NAME:-mineru-pdf-processor-official}"
OFFICIAL_PROCESSOR_VERSION="${OFFICIAL_PROCESSOR_VERSION:-v0.3.0}"
OFFICIAL_BASE_IMAGE="${MINERU_OFFICIAL_BASE_IMAGE:-mineru-official:latest}"

BUSINESS_IMAGE="${BUSINESS_IMAGE_NAME}:${BUSINESS_VERSION}"
ASCEND_PROCESSOR_IMAGE="${ASCEND_PROCESSOR_IMAGE_NAME}:${ASCEND_PROCESSOR_VERSION}"
OFFICIAL_PROCESSOR_IMAGE="${OFFICIAL_PROCESSOR_IMAGE_NAME}:${OFFICIAL_PROCESSOR_VERSION}"

TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
ASSET_ROOT="$OUTPUT_DIR"
IMAGES_DIR="$ASSET_ROOT/images"
FILES_DIR="$ASSET_ROOT/files"
OFFICIAL_DIR="$ASSET_ROOT/official"

step() {
  echo
  echo "==> $*"
}

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "[ERROR] missing command: $1" >&2
    exit 1
  fi
}

require_cmd docker
require_cmd curl
require_cmd tar

cd "$PROJECT_ROOT"
mkdir -p "$IMAGES_DIR" "$FILES_DIR" "$OFFICIAL_DIR"

NPU_DOCKERFILE="$OFFICIAL_DIR/mineru-npu.Dockerfile"
step "download MinerU Ascend npu.Dockerfile"
curl -L \
  "https://gcore.jsdelivr.net/gh/opendatalab/MinerU@master/docker/china/npu.Dockerfile" \
  -o "$NPU_DOCKERFILE"

step "prepare buildx"
docker buildx version
if ! docker buildx inspect local-builder >/dev/null 2>&1; then
  docker buildx create --name local-builder --use
else
  docker buildx use local-builder
fi

NETWORK_ARGS=()
if [[ "$USE_HOST_NETWORK" == "1" ]]; then
  NETWORK_ARGS=(--network host)
fi

if [[ "$SKIP_ASCEND_BASE_BUILD" != "1" ]]; then
  step "build MinerU Ascend base image: $ASCEND_BASE_IMAGE"
  docker buildx build \
    --platform "$PLATFORM" \
    "${NETWORK_ARGS[@]}" \
    --load \
    -t "$ASCEND_BASE_IMAGE" \
    -f "$NPU_DOCKERFILE" \
    .
else
  echo "[INFO] skip Ascend base image build; expecting local image: $ASCEND_BASE_IMAGE"
fi

step "build business image: $BUSINESS_IMAGE"
docker buildx build \
  --platform "$PLATFORM" \
  --load \
  -t "$BUSINESS_IMAGE" \
  --build-arg "BASE_IMAGE=$BASE_IMAGE" \
  --build-arg "PIP_INDEX_URL=$PIP_INDEX_URL" \
  -f docker/Dockerfile \
  .

step "build Ascend processor image: $ASCEND_PROCESSOR_IMAGE"
docker buildx build \
  --platform "$PLATFORM" \
  --load \
  -t "$ASCEND_PROCESSOR_IMAGE" \
  --build-arg "MINERU_ASCEND_BASE_IMAGE=$ASCEND_BASE_IMAGE" \
  --build-arg "PIP_INDEX_URL=$PIP_INDEX_URL" \
  -f docker/processor-ascend/Dockerfile \
  .

if [[ "$INCLUDE_OFFICIAL_PROCESSOR" == "1" ]]; then
  step "build official processor image: $OFFICIAL_PROCESSOR_IMAGE"
  docker buildx build \
    --platform "$PLATFORM" \
    --load \
    -t "$OFFICIAL_PROCESSOR_IMAGE" \
    --build-arg "MINERU_OFFICIAL_BASE_IMAGE=$OFFICIAL_BASE_IMAGE" \
    --build-arg "PIP_INDEX_URL=$PIP_INDEX_URL" \
    -f docker/processor-official/Dockerfile \
    .
fi

step "save image tar files"
docker save -o "$IMAGES_DIR/business-${BUSINESS_VERSION}.tar" "$BUSINESS_IMAGE"
docker save -o "$IMAGES_DIR/processor-ascend-${ASCEND_PROCESSOR_VERSION}.tar" "$ASCEND_PROCESSOR_IMAGE"
if [[ "$INCLUDE_OFFICIAL_PROCESSOR" == "1" ]]; then
  docker save -o "$IMAGES_DIR/processor-official-${OFFICIAL_PROCESSOR_VERSION}.tar" "$OFFICIAL_PROCESSOR_IMAGE"
fi

step "copy server deployment files"
cp -f .env.example "$FILES_DIR/.env.example"
cp -f compose.ascend-stack.yaml "$FILES_DIR/compose.ascend-stack.yaml"
cp -f compose.yaml "$FILES_DIR/compose.yaml"
cp -f compose.processor-ascend.yaml "$FILES_DIR/compose.processor-ascend.yaml"
cp -f README.md "$FILES_DIR/README.md"
cp -f scripts/load_deploy_assets_on_server.sh "$FILES_DIR/load_deploy_assets_on_server.sh"
cp -f scripts/ascend_stack_start.sh "$FILES_DIR/ascend_stack_start.sh"
cp -f scripts/ascend_stack_stop.sh "$FILES_DIR/ascend_stack_stop.sh"
cp -f scripts/test_ascend_stack.py "$FILES_DIR/test_ascend_stack.py"

cat > "$FILES_DIR/CUSTOMER_README.md" <<EOF
# 甲方纯内网服务器导入说明

本交付包已经包含运行所需 Docker 镜像 tar 和部署文件。甲方服务器不需要联网拉镜像，也不需要构建镜像。

## 导入

\`\`\`bash
cd <解压后的 deploy-assets 目录>
bash files/load_deploy_assets_on_server.sh
\`\`\`

## 配置

首次导入后会生成 \`.env\`。请编辑：

\`\`\`env
MINERU_JOB_WORK_DIR=/data/mineru/jobs
ASCEND_PROCESSOR_MODELS_DIR=/data/mineru/models
ASCEND_RT_VISIBLE_DEVICES=0

STORAGE_TYPE=aliyun-oss
ALIYUN_OSS_ENDPOINT=...
ALIYUN_OSS_INTERNAL_ENDPOINT=...
ALIYUN_OSS_BUCKET_NAME=...
ALIYUN_OSS_ACCESS_KEY_ID=...
ALIYUN_OSS_ACCESS_KEY_SECRET=...
\`\`\`

## 启动

\`\`\`bash
docker compose -f compose.ascend-stack.yaml up -d --no-build
\`\`\`

## 检查

\`\`\`bash
curl http://127.0.0.1:18080/healthz
curl http://127.0.0.1:18082/healthz
\`\`\`

业务接口仍然是：

- \`POST /v1/process\`
- \`GET /v1/jobs/{job_id}\`
- \`GET /healthz\`
EOF

cat > "$ASSET_ROOT/manifest.json" <<EOF
{
  "generated_at": "$(date -Iseconds)",
  "platform": "$PLATFORM",
  "business_image": "$BUSINESS_IMAGE",
  "ascend_processor_image": "$ASCEND_PROCESSOR_IMAGE",
  "ascend_base_image": "$ASCEND_BASE_IMAGE",
  "include_official_processor": "$INCLUDE_OFFICIAL_PROCESSOR",
  "server_entry": "files/load_deploy_assets_on_server.sh"
}
EOF

step "write checksums"
(
  cd "$ASSET_ROOT"
  find images files official -type f -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
)

ARCHIVE_PATH="$PROJECT_ROOT/deploy-assets-${TIMESTAMP}.tar.gz"
step "pack deploy assets: $ARCHIVE_PATH"
tar -C "$ASSET_ROOT" -czf "$ARCHIVE_PATH" .

step "write archive checksum"
sha256sum "$ARCHIVE_PATH" > "${ARCHIVE_PATH}.sha256"

echo
echo "[DONE] deploy assets generated"
echo "directory: $ASSET_ROOT"
echo "archive  : $ARCHIVE_PATH"
echo "checksum : ${ARCHIVE_PATH}.sha256"
echo
echo "copy to offline Ascend server, then run:"
echo "  mkdir -p deploy-assets && tar -xzf $(basename "$ARCHIVE_PATH") -C deploy-assets"
echo "  cd deploy-assets"
echo "  bash files/load_deploy_assets_on_server.sh"
