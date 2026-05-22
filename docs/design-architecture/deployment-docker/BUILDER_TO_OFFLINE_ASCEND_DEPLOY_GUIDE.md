# 联网构建服务器到离线昇腾服务器部署包

目标：你的本地电脑不安装 Docker。先在一台可联网、可安装 Docker、但不需要昇腾卡的构建服务器上完成镜像构建和导出；再把产物下载到本地电脑；最后上传到有昇腾卡的服务器离线部署。

## 构建和启动的区别

构建镜像和启动容器不是一回事：

- `docker build` / `docker compose build`：把 Dockerfile、代码、依赖、基础镜像打包成镜像。通常不需要 GPU/NPU 硬件。
- `docker run` / `docker compose up`：真正启动容器并运行服务。昇腾处理容器运行时需要昇腾驱动、CANN、`/dev/davinci*` 设备和 `/usr/local/Ascend/driver`。

所以可以采用这个流程：

```text
联网无卡构建服务器
  -> 拉基础镜像 / 下载依赖 / 构建镜像 / docker save
  -> 生成 deploy-assets-*.tar.gz
  -> 下载到本地电脑
  -> 上传到离线昇腾服务器
  -> docker load
  -> docker compose up -d --no-build
```

注意：构建服务器的 CPU 架构要和昇腾服务器匹配。昇腾 910B 服务器常见是 `linux/arm64`，构建时默认使用 `PLATFORM=linux/arm64`。如果目标昇腾服务器是 x86，则改成 `linux/amd64`。

## 构建服务器准备

构建服务器需要：

- Linux
- Docker
- Docker Buildx
- 能访问 Docker 镜像源、PyPI 镜像源、MinerU GitHub/jsdelivr 地址

确认：

```bash
docker --version
docker buildx version
```

从仓库复制配置：

```bash
cp .env.example .env
```

重点确认：

```env
MINERU_IMAGE_NAME=mineru-pdf-callback-service
MINERU_VERSION=v0.3.0

ASCEND_PROCESSOR_IMAGE_NAME=mineru-pdf-processor-ascend
ASCEND_PROCESSOR_VERSION=v0.3.0
MINERU_ASCEND_BASE_IMAGE=mineru:npu-vllm-latest

BASE_IMAGE=python:3.10-slim-bookworm
PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple
```

## 在构建服务器生成部署包

默认按 `linux/arm64` 构建：

```bash
PLATFORM=linux/arm64 bash scripts/prepare_builder_deploy_assets.sh
```

脚本会做这些事：

1. 下载 MinerU 官方 `docker/china/npu.Dockerfile` 到 `deploy-assets/official/mineru-npu.Dockerfile`。
2. 构建 Ascend 官方基础镜像：`mineru:npu-vllm-latest`。
3. 构建业务编排镜像：`mineru-pdf-callback-service:v0.3.0`。
4. 构建昇腾处理器镜像：`mineru-pdf-processor-ascend:v0.3.0`。
5. `docker save` 导出镜像 tar。
6. 复制服务器部署需要的 compose、启动脚本、测试脚本和 `.env.example`。
7. 生成 `deploy-assets-<timestamp>.tar.gz`。

如果构建服务器已经提前有 `mineru:npu-vllm-latest`：

```bash
SKIP_ASCEND_BASE_BUILD=1 PLATFORM=linux/arm64 bash scripts/prepare_builder_deploy_assets.sh
```

如果构建时网络需要 host 模式：

```bash
USE_HOST_NETWORK=1 PLATFORM=linux/arm64 bash scripts/prepare_builder_deploy_assets.sh
```

## 下载到本地电脑

从构建服务器下载生成的包：

```bash
scp user@builder:/path/to/repo/deploy-assets-20260522-120000.tar.gz .
```

本地电脑不需要 Docker，只负责中转这个 tar 包。

## 上传到离线昇腾服务器

```bash
scp deploy-assets-20260522-120000.tar.gz user@ascend-server:/data/mineru/
```

服务器解包并加载镜像：

```bash
cd /data/mineru
mkdir -p deploy-assets
tar -xzf deploy-assets-20260522-120000.tar.gz -C deploy-assets
cd deploy-assets
bash files/load_deploy_assets_on_server.sh
```

脚本会执行：

```bash
docker load -i images/*.tar
```

并把 `compose.ascend-stack.yaml`、测试脚本和 `.env.example` 放到当前目录。如果没有 `.env`，会生成一份。

## 昇腾服务器启动前配置

编辑 `.env`：

```env
MINERU_JOB_WORK_DIR=/data/mineru/jobs
ASCEND_PROCESSOR_MODELS_DIR=/data/mineru/models
ASCEND_RT_VISIBLE_DEVICES=0

STORAGE_TYPE=aliyun-oss
ALIYUN_OSS_ENDPOINT=...
ALIYUN_OSS_INTERNAL_ENDPOINT=...
ALIYUN_OSS_BUCKET_NAME=...
ALIYUN_OSS_ACCESS_KEY_ID=...
ALIYUN_OSS_ACCESS_KEY_SECRET=...
```

确认昇腾设备和驱动：

```bash
ls /dev/davinci*
ls /usr/local/Ascend/driver
npu-smi info
```

## 启动

```bash
docker compose -f compose.ascend-stack.yaml up -d --no-build
```

检查：

```bash
curl http://127.0.0.1:18080/healthz
curl http://127.0.0.1:18082/healthz
```

## 测试

直测昇腾处理器，不依赖 OSS：

```bash
python3 test_ascend_stack.py --local-pdf ./sample.pdf --skip-business
```

完整业务链路，需要 OSS/MinIO 可用：

```bash
python3 test_ascend_stack.py \
  --local-pdf ./sample.pdf \
  --pdf-url "https://example.com/sample.pdf" \
  --download-result
```

完整链路会走：

```text
业务接口 /v1/process
  -> 下载 PDF
  -> 调昇腾处理容器
  -> 读取解析结果
  -> 生成 txt
  -> 压缩 zip
  -> 上传 OSS/MinIO
  -> 回调 callback_url
```
