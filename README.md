# MinerU PDF 业务编排服务

本项目当前分支将业务服务和 PDF 解析能力解耦：业务 Docker 不再加载 MinerU 模型，也不再占用 GPU。它只负责下载 PDF、调用外部 PDF 处理容器、打包结果、上传 OSS/MinIO，并回调业务系统。

## 架构

```text
业务方
  -> POST /v1/process(file_url, callback_url)
  -> 业务 Docker 下载 PDF 到 /work/jobs/<job_id>/download
  -> 调用外部 PDF 处理器
       - 已部署好的官方 Docker/API
       - 或后续部署在昇腾服务器上的官方 Ascend 镜像服务
  -> 处理产物写入 /work/jobs/<job_id>/parse
  -> 业务 Docker 生成 txt、压缩 zip、上传存储
  -> POST callback_url
```

## 顶层目录

- `service/app.py`：业务 API、下载、处理器调用、打包上传、回调。
- `docker/Dockerfile`：轻量业务镜像，不包含 MinerU、torch、模型文件。
- `compose.yaml`：只启动业务容器。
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
PDF_PROCESSOR_ENDPOINT=http://mineru-processor:8000/v1/process
PDF_PROCESSOR_HEALTH_URL=http://mineru-processor:8000/healthz
PDF_PROCESSOR_HTTP_MODE=path

STORAGE_TYPE=aliyun-oss
ALIYUN_OSS_ENDPOINT=oss-cn-beijing.aliyuncs.com
ALIYUN_OSS_INTERNAL_ENDPOINT=oss-cn-beijing-internal.aliyuncs.com
ALIYUN_OSS_BUCKET_NAME=fujian-public
ALIYUN_OSS_ACCESS_KEY_ID=your-ak
ALIYUN_OSS_ACCESS_KEY_SECRET=your-sk
```

如果外部处理器在另一个 Docker 容器中通过路径处理文件，两个容器需要挂载同一个宿主机任务目录，并且容器内路径保持一致，例如都挂载为 `/work/jobs`。

## 启动

```bash
bash scripts/docker_build.sh
bash scripts/docker_start.sh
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
