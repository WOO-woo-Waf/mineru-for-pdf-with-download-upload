# 甲方纯内网镜像交付方案

当前交付目标：我们准备完整 Docker 镜像交付包，下载到本地电脑后发给甲方；甲方在纯内网昇腾服务器上只做 `docker load` 和 `docker compose up -d --no-build`，不联网、不构建。

## 角色分工

```text
联网构建服务器
  构建镜像
  docker save
  生成 deploy-assets-*.tar.gz + sha256

本地电脑
  下载交付包
  转发给甲方
  不需要 Docker

甲方纯内网昇腾服务器
  解压交付包
  docker load
  编辑 .env
  docker compose up -d --no-build
```

## 交付包内容

`deploy-assets-*.tar.gz` 内包含：

```text
images/
  business-v0.3.0.tar
  processor-ascend-v0.3.0.tar

files/
  compose.ascend-stack.yaml
  .env.example
  load_deploy_assets_on_server.sh
  test_ascend_stack.py
  CUSTOMER_README.md

official/
  mineru-npu.Dockerfile

manifest.json
SHA256SUMS
```

`processor-ascend-v0.3.0.tar` 是最终运行镜像，包含它依赖的官方 Ascend 基础镜像层。甲方不需要再下载官方 MinerU 镜像或运行官方 Dockerfile 构建。

## 为什么不是直接下载官方镜像

MinerU 官方 Ascend 方案提供的是 `npu.Dockerfile` 构建方式，不是一个可直接交付给甲方的最终业务镜像。

官方 Dockerfile 负责构建 MinerU Ascend 能力镜像；本仓库还需要在其上加 HTTP wrapper，并搭配业务编排容器。因此最终交付给甲方的是我们构建好的两个镜像 tar：

- `mineru-pdf-callback-service:v0.3.0`
- `mineru-pdf-processor-ascend:v0.3.0`

## 在联网构建服务器生成交付包

构建服务器需要 Docker 和网络，不需要昇腾卡。

```bash
cp .env.example .env
PLATFORM=linux/arm64 bash scripts/prepare_builder_deploy_assets.sh
```

生成：

```text
deploy-assets-20260522-120000.tar.gz
deploy-assets-20260522-120000.tar.gz.sha256
```

如果甲方昇腾服务器是 x86 架构，改为：

```bash
PLATFORM=linux/amd64 bash scripts/prepare_builder_deploy_assets.sh
```

架构必须和甲方服务器一致。昇腾 910B 常见是 `linux/arm64`，但仍应让甲方执行 `uname -m` 确认。

## 本地电脑转交

本地电脑不需要 Docker，只下载和发送文件：

```bash
scp user@builder:/path/to/deploy-assets-20260522-120000.tar.gz .
scp user@builder:/path/to/deploy-assets-20260522-120000.tar.gz.sha256 .
```

然后把这两个文件发给甲方。

## 甲方服务器导入

甲方在纯内网服务器上执行：

```bash
mkdir -p /data/mineru/deploy-assets
tar -xzf deploy-assets-20260522-120000.tar.gz -C /data/mineru/deploy-assets
cd /data/mineru/deploy-assets
bash files/load_deploy_assets_on_server.sh
```

导入脚本会：

1. 校验 `SHA256SUMS`。
2. `docker load -i images/*.tar`。
3. 复制 compose、测试脚本和 `.env.example`。
4. 如果没有 `.env`，生成一份 `.env`。

## 甲方启动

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

启动：

```bash
docker compose -f compose.ascend-stack.yaml up -d --no-build
```

检查：

```bash
curl http://127.0.0.1:18080/healthz
curl http://127.0.0.1:18082/healthz
```

## 完整链路

```text
业务方 POST /v1/process
  -> 业务容器下载 PDF
  -> 业务容器把文件放到 /work/jobs/<job_id>/download
  -> 业务容器调用 mineru-processor-ascend:8000/v1/process
  -> 昇腾处理容器调用 mineru CLI
  -> 昇腾处理容器输出到 /work/jobs/<job_id>/parse
  -> 业务容器生成 txt
  -> 业务容器压缩 zip
  -> 业务容器上传 OSS/MinIO
  -> 业务容器回调 callback_url
```

## 测试

先测试昇腾处理容器，不依赖 OSS：

```bash
python3 test_ascend_stack.py --local-pdf ./sample.pdf --skip-business
```

再测试完整链路，需要 OSS/MinIO 配置可用：

```bash
python3 test_ascend_stack.py \
  --local-pdf ./sample.pdf \
  --pdf-url "https://example.com/sample.pdf" \
  --download-result
```
