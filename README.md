# MinerU PDF 业务编排服务

本项目当前分支将业务服务和 PDF 解析能力解耦。仓库内维护三类本地镜像：业务编排镜像、通用官方 MinerU 处理器镜像、昇腾官方 MinerU 处理器镜像。业务 Docker 不再加载 MinerU 模型，也不再占用 GPU，只负责下载 PDF、调用处理容器、打包结果、上传 OSS/MinIO，并回调业务系统。

## 架构

```text
业务方
  -> POST /v1/process(file_url, callback_url)
  -> 业务 Docker 下载 PDF 到 /work/jobs/<job_id>/download
  -> 调用外部 PDF 处理器
       - processor-official: 通用官方 MinerU Docker wrapper
       - processor-ascend: 昇腾官方 MinerU Docker wrapper
  -> 处理产物写入 /work/jobs/<job_id>/parse
  -> 业务 Docker 生成 txt、压缩 zip、上传存储
  -> POST callback_url
```

## 顶层目录

- `service/app.py`：业务 API、下载、处理器调用、打包上传、回调。
- `docker/Dockerfile`：轻量业务镜像，不包含 MinerU、torch、模型文件。
- `docker/processor-official/Dockerfile`：通用官方 MinerU 处理器 wrapper。
- `docker/processor-ascend/Dockerfile`：昇腾官方 MinerU 处理器 wrapper。
- `compose.yaml`：业务容器。
- `compose.processor-official.yaml`：通用官方处理容器。
- `compose.processor-ascend.yaml`：昇腾处理容器。
- `scripts/`：构建、启动、发布和测试脚本。
- `docs/design-architecture/README.md`：设计、部署、集成和调研文档索引。
- `.env.example`：部署参数模板。

## PDF 处理器模式

通过 `PDF_PROCESSOR_BACKEND` 选择处理器：

- `external-http`：默认模式，调用已部署 PDF 处理服务。
- `external-command`：执行命令触发处理器，例如 `docker exec` 或宿主机脚本。
- `local-mineru`：兼容旧模式，但当前业务镜像默认不包含 MinerU 依赖。

`external-http` 支持两种请求方式：

- `PDF_PROCESSOR_HTTP_MODE=path`：发送 JSON，包含 `input_path`、`file_path`、`output_dir`。要求业务容器和处理容器共享同一个任务目录。
- `PDF_PROCESSOR_HTTP_MODE=multipart`：以 multipart 上传 PDF 文件，处理器可返回 ZIP、Markdown 文本或 JSON。

处理器返回支持：

- 直接返回 ZIP 响应体。
- 返回 JSON，并通过 `zip_url`、`result_url` 或 `download_url` 提供结果 ZIP。
- 返回 JSON 中的 `output_dir` 或 `result_dir`，业务服务从该目录读取产物。
- 返回 JSON 中的 `markdown`、`md_text` 或 `files`。
- 返回异步任务 `job_id`/`task_id`，配合 `PDF_PROCESSOR_POLL_URL_TEMPLATE` 轮询。

## 最小配置

```bash
cp .env.example .env
```

关键配置：

```env
SERVICE_PORT=18080
MINERU_JOB_WORK_DIR=./temp/jobs

PDF_PROCESSOR_BACKEND=external-http
PDF_PROCESSOR_ENDPOINT=http://host.docker.internal:18081/v1/process
PDF_PROCESSOR_HEALTH_URL=http://host.docker.internal:18081/healthz
PDF_PROCESSOR_HTTP_MODE=path

STORAGE_TYPE=aliyun-oss
ALIYUN_OSS_ENDPOINT=oss-cn-beijing.aliyuncs.com
ALIYUN_OSS_INTERNAL_ENDPOINT=oss-cn-beijing-internal.aliyuncs.com
ALIYUN_OSS_BUCKET_NAME=fujian-public
ALIYUN_OSS_ACCESS_KEY_ID=your-ak
ALIYUN_OSS_ACCESS_KEY_SECRET=your-sk
```

如果外部处理器在另一个 Docker 容器中通过路径处理文件，两个容器需要挂载同一个宿主机任务目录，并且容器内路径保持一致，例如都挂载为 `/work/jobs`。

## 三个镜像

| 镜像 | 作用 | 构建脚本 | 启动脚本 | 推送脚本 |
| --- | --- | --- | --- | --- |
| business | 下载、调处理器、打包上传、回调 | `scripts/business_build.sh` | `scripts/business_start.sh` | `scripts/business_push.sh` |
| processor-official | 通用官方 MinerU 处理器 | `scripts/processor_official_build.sh` | `scripts/processor_official_start.sh` | `scripts/processor_official_push.sh` |
| processor-ascend | 昇腾官方 MinerU 处理器 | `scripts/processor_ascend_build.sh` | `scripts/processor_ascend_start.sh` | `scripts/processor_ascend_push.sh` |

全部推送：

```bash
bash scripts/docker_push_all.sh
```

推送目标由 `.env` 中的 `IMAGE_REPOSITORY_PREFIX` 控制；未设置时使用 `HARBOR_URL/HARBOR_PROJECT`。

## 联网构建服务器准备离线部署包

你的本地电脑不需要安装 Docker。先在一台可联网、可安装 Docker、但不需要昇腾卡的构建服务器上生成离线包：

```bash
PLATFORM=linux/arm64 bash scripts/prepare_builder_deploy_assets.sh
```

脚本会下载 MinerU 官方 Ascend Dockerfile，构建业务镜像和昇腾处理器镜像，导出 Docker tar，并生成 `deploy-assets-<时间>.tar.gz`。你可以把这个包下载到本地电脑，再上传到离线昇腾服务器。

```bash
mkdir -p deploy-assets
tar -xzf deploy-assets-<时间>.tar.gz -C deploy-assets
cd deploy-assets
bash files/load_deploy_assets_on_server.sh
```

详细说明见 [联网构建服务器到离线昇腾服务器部署包](docs/design-architecture/deployment-docker/BUILDER_TO_OFFLINE_ASCEND_DEPLOY_GUIDE.md)。

如果是交付给甲方纯内网服务器，最终交付物就是：

- `deploy-assets-<时间>.tar.gz`
- `deploy-assets-<时间>.tar.gz.sha256`

甲方只需要解包、`docker load`、配置 `.env` 并用 `--no-build` 启动，不需要联网构建。交付说明见 [甲方纯内网镜像交付方案](docs/design-architecture/deployment-docker/CUSTOMER_OFFLINE_IMAGE_DELIVERY_GUIDE.md)。

## 业务容器 + 昇腾处理容器同机部署

生产优先使用组合 compose，让两个容器在同一个 Docker 网络内联动：

```bash
bash scripts/ascend_stack_build_on_server.sh
bash scripts/ascend_stack_start.sh
```

组合文件是 `compose.ascend-stack.yaml`，包含：

- `mineru-pdf-callback-service`：对外提供原业务接口。
- `mineru-processor-ascend`：对内提供 PDF 处理接口。

`ascend_stack_build_on_server.sh` 会先按 MinerU 官方 `docker/china/npu.Dockerfile` 构建 `mineru:npu-vllm-latest`，再构建本仓库的业务镜像和昇腾处理器 wrapper。如果服务器已经提前构建过 `mineru:npu-vllm-latest`，脚本会复用已有镜像。

外部业务方接口保持不变：

- `GET /healthz`
- `POST /v1/process`
- `GET /v1/jobs/{job_id}`

容器内联动方式：

```text
业务容器 /v1/process
  -> 下载 file_url 到 /work/jobs/<job_id>/download
  -> POST http://mineru-processor-ascend:8000/v1/process
  -> 昇腾处理容器读取 /work/jobs/<job_id>/download/input.pdf
  -> 昇腾处理容器写入 /work/jobs/<job_id>/parse
  -> 业务容器压缩 /work/jobs/<job_id>/parse
  -> 上传 OSS/MinIO
  -> 回调 callback_url
```

两个容器共享同一个宿主机目录：

```env
MINERU_JOB_WORK_DIR=./temp/jobs
```

停止：

```bash
bash scripts/ascend_stack_stop.sh
```

联动测试脚本：

```bash
python3 scripts/test_ascend_stack.py \
  --local-pdf ./sample.pdf \
  --pdf-url "https://example.com/sample.pdf" \
  --download-result
```

测试分三段：

- 检查业务容器和昇腾处理容器 `/healthz`。
- 用 `--local-pdf` 直测昇腾处理容器 `/v1/process`。
- 用 `--pdf-url` 按原业务接口 `/v1/process` 跑完整链路并等待回调。

## 启动

```bash
bash scripts/processor_official_build.sh
bash scripts/processor_official_start.sh

bash scripts/business_build.sh
bash scripts/business_start.sh
```

健康检查：

```bash
curl http://127.0.0.1:18080/healthz
```

停止：

```bash
bash scripts/docker_stop.sh
```

## API

提交任务：

```bash
curl -X POST "http://127.0.0.1:18080/v1/process" \
  -H "Content-Type: application/json" \
  -d '{
    "file_url": "https://example.com/input.pdf",
    "callback_url": "https://your-system.example.com/callback/mineru",
    "request_id": "biz-001",
    "method": "auto",
    "lang": "ch",
    "dump_middle_json": true,
    "dump_model_output": true,
    "dump_orig_pdf": true,
    "dump_content_list": true
  }'
```

查询任务：

```bash
curl http://127.0.0.1:18080/v1/jobs/<job_id>
```

成功回调字段：

- `job_id`
- `request_id`
- `status=succeeded`
- `storage_type`
- `zip_url`
- `zip_storage_uri`
- `zip_oss_uri`
- `finished_at`

失败时会回调：

- `job_id`
- `request_id`
- `status=failed`
- `error`
- `finished_at`

## 处理器命令模式

当外部处理器没有 HTTP API，但可以通过命令触发时：

```env
PDF_PROCESSOR_BACKEND=external-command
PDF_PROCESSOR_COMMAND=docker exec mineru-processor mineru -p {input_pdf} -o {output_dir} -m {method} -l {lang}
```

可用占位符：

- `{input_pdf}` / `{input_path}` / `{file_path}`
- `{output_dir}`
- `{method}`
- `{lang}`
- `{formula_enable}`
- `{table_enable}`
- `{dump_middle_json}`
- `{dump_model_output}`
- `{dump_orig_pdf}`
- `{dump_content_list}`

## 文档

- [外部 PDF 处理器部署与接入](docs/design-architecture/deployment-docker/EXTERNAL_PDF_PROCESSOR_DEPLOYMENT_GUIDE.md)
- [回调集成说明](docs/design-architecture/api-integration/CALLBACK_INTEGRATION_GUIDE.md)
- [业务任务机制说明](docs/design-architecture/api-integration/BUSINESS_TASK_MECHANISM_GUIDE.md)
- [MinerU Ascend 910B 官方镜像调研](docs/design-architecture/research-assessment/MINERU_ASCEND_910B_OFFICIAL_IMAGE_RESEARCH.md)
