# 外部 PDF 处理器部署与接入

本文描述当前业务服务的新部署形态：业务 Docker 只做文件下载、处理器调用、结果打包上传和回调；PDF 解析能力由另一个 Docker 服务提供。

## 目标形态

```text
业务 Docker
  下载 PDF
  将 PDF 放到共享任务目录
  调用 PDF 处理 Docker
  读取处理产物
  生成 txt
  打包 zip
  上传 OSS/MinIO
  回调业务方
```

PDF 处理 Docker 可以有两种来源：

- 已部署好的官方 Docker/API 服务。
- 后续在昇腾服务器上基于官方 Ascend Dockerfile 自建的处理服务。

两种来源都通过同一套 `PDF_PROCESSOR_*` 配置接入。

## 三个本地镜像

当前仓库按三个镜像管理：

| 镜像 | Compose | 说明 |
| --- | --- | --- |
| `mineru-pdf-callback-service` | `compose.yaml` | 业务编排容器 |
| `mineru-pdf-processor-official` | `compose.processor-official.yaml` | 通用官方 MinerU 处理容器 wrapper |
| `mineru-pdf-processor-ascend` | `compose.processor-ascend.yaml` | 昇腾官方 MinerU 处理容器 wrapper |

对应脚本：

```bash
bash scripts/business_build.sh
bash scripts/business_start.sh
bash scripts/business_push.sh

bash scripts/processor_official_build.sh
bash scripts/processor_official_start.sh
bash scripts/processor_official_push.sh

bash scripts/processor_ascend_build.sh
bash scripts/processor_ascend_start.sh
bash scripts/processor_ascend_push.sh
```

全部推送：

```bash
bash scripts/docker_push_all.sh
```

## 推荐目录约定

业务服务会在 `JOB_WORK_ROOT` 下为每个任务创建目录：

```text
/work/jobs/<job_id>/
  download/
    input.pdf
  parse/
    <processor outputs>
  output/
    input.zip
```

如果处理器采用路径模式，业务容器和处理器容器必须共享同一个宿主机目录，并且容器内路径建议都挂载为 `/work/jobs`。

## 业务容器 + 昇腾处理容器同机部署

两容器部署在同一台昇腾服务器时，推荐使用组合 compose：

```bash
bash scripts/ascend_stack_build_on_server.sh
bash scripts/ascend_stack_start.sh
```

组合文件：`compose.ascend-stack.yaml`

它会同时启动：

- `mineru-pdf-callback-service`：业务编排容器，对外暴露原接口 `:18080`。
- `mineru-processor-ascend`：昇腾处理容器，对外暴露调试端口 `:18082`，业务容器内部通过 Docker 服务名访问 `http://mineru-processor-ascend:8000`。

`ascend_stack_build_on_server.sh` 的构建顺序是：

1. 下载或复用 MinerU 官方 Ascend `npu.Dockerfile`。
2. 构建官方 Ascend 基础镜像 `mineru:npu-vllm-latest`。
3. 构建业务编排镜像。
4. 构建本仓库的昇腾处理器 wrapper 镜像。

核心联动配置：

```yaml
PDF_PROCESSOR_ENDPOINT: http://mineru-processor-ascend:8000/v1/process
PDF_PROCESSOR_HEALTH_URL: http://mineru-processor-ascend:8000/healthz
PDF_PROCESSOR_HTTP_MODE: path
```

两边共享同一个任务目录：

```yaml
${MINERU_JOB_WORK_DIR:-./temp/jobs}:/work/jobs
```

请求流转：

```text
POST /v1/process
  -> 业务容器下载 PDF 到 /work/jobs/<job_id>/download
  -> 业务容器调用 mineru-processor-ascend:8000/v1/process
  -> 昇腾处理容器读取 input_path
  -> 昇腾处理容器写入 output_dir
  -> 业务容器读取 parse 目录，生成 txt
  -> 业务容器压缩 zip，上传 OSS/MinIO
  -> 业务容器回调 callback_url
```

停止：

```bash
bash scripts/ascend_stack_stop.sh
```

默认使用 `/dev/davinci0` 和 `ASCEND_RT_VISIBLE_DEVICES=0`。如果服务器使用其他卡，需要同步调整 `compose.ascend-stack.yaml` 中的 `devices` 和 `.env` 中的 `ASCEND_RT_VISIBLE_DEVICES`。

## 联动测试

测试脚本：

```bash
python3 scripts/test_ascend_stack.py \
  --local-pdf ./sample.pdf \
  --pdf-url "https://example.com/sample.pdf" \
  --download-result
```

测试分三段：

1. 检查业务容器 `/healthz` 和昇腾处理容器 `/healthz`。
2. 如果传入 `--local-pdf`，直接调用昇腾处理器 `/v1/process`，验证共享目录和 MinerU 解析能力，不依赖 OSS/MinIO。
3. 如果传入 `--pdf-url`，调用原业务接口 `/v1/process`，验证下载、处理器调用、压缩、上传、回调完整链路。

完整链路测试要求存储配置可用，因为业务容器会在解析后上传 zip。回调默认使用：

```text
http://host.docker.internal:19020/callback/mineru
```

组合 compose 已为业务容器配置 `host.docker.internal:host-gateway`，所以业务容器可以回调宿主机上的测试脚本。

## HTTP 路径模式

适合已经部署好的处理器容器暴露 HTTP 接口，并能读取共享路径。

```env
PDF_PROCESSOR_BACKEND=external-http
PDF_PROCESSOR_ENDPOINT=http://host.docker.internal:18081/v1/process
PDF_PROCESSOR_HEALTH_URL=http://host.docker.internal:18081/healthz
PDF_PROCESSOR_HTTP_MODE=path
```

业务服务会向 `PDF_PROCESSOR_ENDPOINT` 发送 JSON：

```json
{
  "input_path": "/work/jobs/<job_id>/download/input.pdf",
  "file_path": "/work/jobs/<job_id>/download/input.pdf",
  "output_dir": "/work/jobs/<job_id>/parse",
  "method": "auto",
  "lang": "ch",
  "formula_enable": true,
  "table_enable": true,
  "dump_md": true,
  "dump_middle_json": true,
  "dump_model_output": true,
  "dump_orig_pdf": true,
  "dump_content_list": true
}
```

处理器可以直接把结果写入 `output_dir`，然后返回：

```json
{"status": "succeeded"}
```

也可以返回：

```json
{"status": "succeeded", "output_dir": "/work/jobs/<job_id>/parse"}
```

## HTTP 上传模式

如果处理器不能读取共享路径，可使用 multipart 上传：

```env
PDF_PROCESSOR_BACKEND=external-http
PDF_PROCESSOR_ENDPOINT=http://mineru-processor:8000/v1/process
PDF_PROCESSOR_HTTP_MODE=multipart
```

处理器返回方式可以是：

- `application/zip` 响应体。
- JSON 中包含 `zip_url` / `result_url` / `download_url`。
- JSON 中包含 `markdown` / `md_text` / `files`。

## 异步处理器

如果处理器提交后只返回任务 ID：

```json
{"status": "running", "job_id": "abc"}
```

配置轮询模板：

```env
PDF_PROCESSOR_POLL_URL_TEMPLATE=http://mineru-processor:8000/v1/jobs/{job_id}
PDF_PROCESSOR_TIMEOUT_SECONDS=3600
PDF_PROCESSOR_POLL_INTERVAL_SECONDS=5
```

业务服务会轮询到 `succeeded` / `failed` / `error` 等终态，再读取产物。

## 命令模式

如果处理器只能通过命令触发：

```env
PDF_PROCESSOR_BACKEND=external-command
PDF_PROCESSOR_COMMAND=docker exec mineru-processor mineru -p {input_pdf} -o {output_dir} -m {method} -l {lang}
```

该模式适合短期过渡。生产环境更建议用 HTTP API，因为 Docker-in-Docker、docker socket 权限和命令注入风险都更难管控。

## 昇腾部署衔接

昇腾服务器上的 MinerU 官方镜像服务应尽量对外暴露与上述 HTTP 路径模式一致的接口：

- 接收 `input_path` 和 `output_dir`。
- 在 `output_dir` 写入 MinerU 产物。
- 返回 `status=succeeded` 或失败原因。

这样业务 Docker 不需要区分处理器底层是 NVIDIA、Ascend，还是已经部署好的官方服务，只需要切换 `PDF_PROCESSOR_ENDPOINT`。
