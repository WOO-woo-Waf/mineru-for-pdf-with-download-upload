# MinerU 原生接口、现有实现与合并工作量评估

本文按以下顺序回答问题：

1. MinerU 原生接口逻辑。
2. 现有两套实现能力：
   - `v0.1.3`：当前挂在服务器上运行的版本。
   - `v0.2.0`：后续引入 `hybrid-http-client` 和 `mineru-openai-server` 的版本。
3. MinerU 合并后，把现版交互逻辑拆过去的工作量。

结论先行：

- MinerU 原生接口解决的是“文件解析”，不是完整业务交互闭环。
- 当前服务器运行的 `v0.1.3` 是单容器 `pipeline + do_parse` 方案，模型在业务服务进程内加载并跑在 GPU 上。
- `v0.2.0` 是业务服务 + `mineru-openai-server` 双容器方案，业务服务通过 CLI 调 MinerU，VLM 推理由 sidecar 承担。
- 无论融合哪种 MinerU 原版部署，`file_url`、`callback_url`、`request_id`、OSS/MinIO 上传、ZIP 交付、失败回调这些都是业务包装层能力，需要单独拆出来或保留在 adapter 服务中。

## 1. MinerU 原生接口逻辑

MinerU 原生提供的是文档解析能力，主要入口包括 CLI、`mineru-api`、`mineru-openai-server` 和 `mineru-router`。

### 1.1 CLI

典型命令：

```bash
mineru -p <input_path> -o <output_path>
```

常用参数：

| 参数 | 含义 |
|---|---|
| `-p, --path` | 输入文件或目录 |
| `-o, --output` | 输出目录 |
| `--api-url` | 已有 MinerU FastAPI 服务地址；不传时 CLI 会自动拉起临时 `mineru-api` |
| `-m, --method` | 解析方法：`auto` / `txt` / `ocr` |
| `-b, --backend` | 解析后端：`pipeline` / `hybrid-auto-engine` / `hybrid-http-client` / `vlm-auto-engine` / `vlm-http-client` |
| `-l, --lang` | OCR 语言 |
| `-u, --url` | http-client 模式下的 OpenAI 兼容服务地址 |
| `-f, --formula` | 是否启用公式解析 |
| `-t, --table` | 是否启用表格解析 |

CLI 适合本地文件路径输入，原生语义是：

```text
本地文件/目录
  -> MinerU 解析
  -> 输出到本地目录
```

它不原生处理：

- `file_url` 下载。
- 业务 `callback_url`。
- `request_id` 透传。
- OSS / MinIO 上传。
- 业务侧 ZIP 字段约定。

### 1.2 mineru-api

`mineru-api` 是 MinerU 原生 FastAPI 服务：

```bash
mineru-api --host 0.0.0.0 --port 8000
```

原生接口包括：

| 接口 | 含义 |
|---|---|
| `GET /health` | 健康检查 |
| `POST /tasks` | 异步任务提交 |
| `POST /file_parse` | 同步解析，内部也走任务管理器 |
| `GET /tasks/{task_id}` | 查询任务状态 |
| `GET /tasks/{task_id}/result` | 获取任务结果 |

原生接口更接近：

```text
上传文件
  -> MinerU 任务
  -> 查询结果或直接返回解析结果
```

它和当前业务接口 `/v1/process` 不等价。

当前业务接口是：

```text
提交 file_url + callback_url
  -> 服务后台下载文件
  -> 解析
  -> 上传结果到对象存储
  -> 回调业务系统
```

因此如果后续接入原版 `mineru-api`，仍需要保留一层业务 adapter。

### 1.3 mineru-openai-server

`mineru-openai-server` 是 OpenAI 兼容推理服务，用于 `vlm-http-client` 或 `hybrid-http-client` 后端。

典型启动：

```bash
mineru-openai-server --host 0.0.0.0 --port 30000 --engine vllm
```

典型调用：

```bash
mineru -p <input_path> -o <output_path> -b hybrid-http-client -u http://127.0.0.1:30000
```

注意：

- `mineru-openai-server` 不是完整业务解析接口，它只是 VLM / hybrid 推理后端。
- 如果只接它，业务服务仍要自己执行文件下载、MinerU CLI/API 调用、产物处理、上传和回调。

### 1.4 mineru-router

`mineru-router` 用于多服务、多 GPU 编排。它对外暴露与 `mineru-api` 类似的接口：

- `/health`
- `/tasks`
- `/file_parse`
- `/tasks/{task_id}`
- `/tasks/{task_id}/result`

如果后续要做多 GPU、多实例统一入口，可以考虑 `mineru-router` 或业务侧队列，而不是把调度能力继续堆在当前 FastAPI 进程里。

## 2. 现有实现一：v0.1.3 当前服务器运行版

`v0.1.3` 是当前挂在服务器上运行的版本。它是单容器 `pipeline + 进程内 do_parse` 方案。

### 2.1 v0.1.3 对外接口

对外仍是业务接口：

| 接口 | 作用 |
|---|---|
| `POST /v1/process` | 提交解析任务 |
| `GET /v1/jobs/{job_id}` | 查询内存任务状态 |
| `GET /healthz` | 健康检查 |

`POST /v1/process` 请求体：

| 字段 | 含义 |
|---|---|
| `file_url` | PDF 下载地址 |
| `callback_url` | 处理完成后的回调地址 |
| `request_id` | 业务请求 ID，原样透传 |
| `method` | MinerU 解析方法，默认 `auto` |
| `lang` | OCR 语言，默认 `ch` |

这套接口不是 MinerU 原生接口，而是业务包装接口。

### 2.2 v0.1.3 处理链路

`v0.1.3` 的核心链路：

```text
POST /v1/process
  -> 校验 file_url / callback_url
  -> 生成 job_id
  -> 写入进程内 _jobs，状态 queued
  -> FastAPI BackgroundTasks 执行 _process
  -> 下载 PDF 到 /work/jobs/{job_id}/download
  -> read_fn 读取 PDF bytes
  -> do_parse(..., backend="pipeline")
  -> 生成 Markdown 等 MinerU 产物
  -> Markdown 转 TXT
  -> 打包 ZIP
  -> 上传 OSS / MinIO
  -> 回调 callback_url
```

失败链路：

```text
任意步骤异常
  -> 状态更新 failed
  -> 回调 callback_url，payload 带 error
```

### 2.3 v0.1.3 如何在 GPU 上跑模型

`v0.1.3` 是业务服务进程内直接跑 MinerU pipeline。

关键代码形态：

```python
from mineru.backend.pipeline.pipeline_analyze import ModelSingleton
from mineru.cli.common import do_parse, read_fn

ModelSingleton().get_model(
    lang=lang,
    formula_enable=formula_enable,
    table_enable=table_enable,
)

do_parse(
    output_dir=str(parse_root),
    pdf_file_names=[pdf_path.stem],
    pdf_bytes_list=[pdf_bytes],
    p_lang_list=[lang],
    backend="pipeline",
    parse_method=method,
    formula_enable=formula_enable,
    table_enable=table_enable,
    f_dump_md=True,
    f_dump_middle_json=False,
    f_dump_model_output=False,
    f_dump_orig_pdf=False,
    f_dump_content_list=False,
)
```

运行方式：

```text
uvicorn service.app:app
  -> startup_event
  -> _ensure_runtime_env
  -> MINERU_DEVICE_MODE=cuda 或 cuda:{GPU_ID}
  -> _preload_models
  -> ModelSingleton().get_model(...)
  -> do_parse 复用已加载模型
```

也就是说：

- 模型和业务 API 在同一个 Python 进程里。
- GPU 显存主要由 `mineru-gpu-callback-service` 这个容器占用。
- 不依赖 `mineru-openai-server`。
- 不走 `hybrid-http-client`。
- 主要使用 `/models/pipeline`。

### 2.4 v0.1.3 Docker 自部署形态

`v0.1.3` 是单容器：

```yaml
services:
  mineru-gpu-callback-service:
    gpus: all
    ports:
      - ${SERVICE_PORT:-18080}:18080
    environment:
      MINERU_MODEL_SOURCE: local
      MINERU_DEVICE_MODE: cuda
      MINERU_DEVICE: cuda
      MINERU_TOOLS_CONFIG_JSON: /root/mineru.json
    volumes:
      - ./service:/opt/app/service
      - ${MINERU_JOB_WORK_DIR:-./temp/jobs}:/work/jobs
      - ${MINERU_HOST_MODELS_DIR:-./models}:/models:ro
```

镜像主要安装：

```text
mineru[pipeline]
torch / torchvision / torchaudio
fastapi / uvicorn / requests / oss2 / minio / loguru
```

模型配置：

```json
{
  "models-dir": {
    "pipeline": "/models/pipeline",
    "vlm": "/models/vlm"
  },
  "config_version": "1.3.0"
}
```

部署时已经挂载模型路径，因此 `DOWNLOAD_MODELS_AT_BUILD=0` 没问题。关键是保证宿主机目录结构满足：

```text
${MINERU_HOST_MODELS_DIR}
  /pipeline
  /vlm    # v0.1.3 不是核心依赖，可存在但主要使用 pipeline
```

### 2.5 v0.1.3 交付结果

`v0.1.3` 的后期提交已经是 ZIP 交付。

成功回调：

```json
{
  "job_id": "...",
  "request_id": "...",
  "status": "succeeded",
  "storage_type": "aliyun-oss",
  "zip_url": "https://...",
  "zip_storage_uri": "oss://bucket/path/file.zip",
  "zip_oss_uri": "oss://bucket/path/file.zip",
  "finished_at": "..."
}
```

失败回调：

```json
{
  "job_id": "...",
  "request_id": "...",
  "status": "failed",
  "error": "...",
  "finished_at": "..."
}
```

### 2.6 v0.1.3 能力边界

`v0.1.3` 的优点：

- 部署简单，单容器。
- 当前服务器已跑通。
- 业务接口稳定。
- 模型路径挂载清晰。
- 业务交互闭环完整：下载、解析、上传、回调。

`v0.1.3` 的限制：

- 使用 MinerU 内部 Python API：`ModelSingleton`、`read_fn`、`do_parse`，后续跟随原版升级时兼容性风险更高。
- `_jobs` 是进程内内存，容器重启后任务状态丢失。
- `_parse_lock` 让核心解析串行执行。
- 单容器内 API 和模型共享资源，服务稳定性与模型推理强耦合。
- 不具备原生 `mineru-api` 的任务保留、清理、结果查询等完整机制。

## 3. 现有实现二：v0.2.0 双容器 hybrid/VLM 版

`v0.2.0` 引入了 `hybrid-http-client` 和 `mineru-openai-server` sidecar。

它不是当前服务器运行主线，但代表后续升级方向。

### 3.1 v0.2.0 对外接口

对外接口仍保持业务接口：

| 接口 | 作用 |
|---|---|
| `POST /v1/process` | 提交解析任务 |
| `GET /v1/jobs/{job_id}` | 查询内存任务状态 |
| `GET /healthz` | 健康检查，同时检查 sidecar |

请求字段相比 `v0.1.3` 增加了产物开关：

| 字段 | 含义 |
|---|---|
| `dump_middle_json` | 是否保留 middle json |
| `dump_model_output` | 是否保留 model output |
| `dump_orig_pdf` | 是否保留原始 PDF |
| `dump_content_list` | 是否保留 content list |

### 3.2 v0.2.0 处理链路

```text
POST /v1/process
  -> 下载 PDF
  -> subprocess.run(["mineru", ...])
  -> MinerU CLI 使用 hybrid-http-client
  -> 调用 mineru-openai-server
  -> GPU 上跑 VLM 推理
  -> 生成 MinerU 产物
  -> Markdown 转 TXT
  -> 按 dump 开关裁剪产物
  -> 打 ZIP
  -> 上传 OSS / MinIO
  -> 回调 callback_url
```

核心命令类似：

```bash
mineru \
  -p <pdf_path> \
  -o <parse_root> \
  -b hybrid-http-client \
  -f true \
  -t true \
  -m auto \
  -l ch \
  -u http://mineru-openai-server:30000
```

### 3.3 v0.2.0 Docker 自部署形态

`v0.2.0` 是双容器：

```text
mineru-gpu-callback-service
  -> 业务 API、下载、CLI 调用、ZIP、OSS/MinIO、回调

mineru-openai-server
  -> OpenAI-compatible VLM server
  -> vLLM
  -> GPU
```

`mineru-gpu-callback-service` 关键环境变量：

```env
MINERU_PARSE_BACKEND=hybrid-http-client
MINERU_OPENAI_SERVER_URL=http://mineru-openai-server:30000
MINERU_VL_MODEL_NAME=OpenDataLab/MinerU2.5-Pro-2604-1.2B
MINERU_TOOLS_CONFIG_JSON=/root/mineru.json
```

`mineru-openai-server` 启动：

```bash
mineru-openai-server \
  --host 0.0.0.0 \
  --port 30000 \
  --engine vllm \
  --trust-remote-code --max-model-len 16384
```

模型目录仍建议挂载：

```yaml
volumes:
  - ${MINERU_HOST_MODELS_DIR:-./models}:/models:ro
```

`v0.2.0` 需要 `/models/vlm`，并且 `hybrid-http-client` 仍可能需要 pipeline 相关依赖。

### 3.4 v0.2.0 如何在 GPU 上跑模型

`v0.2.0` 的 GPU 主要由 `mineru-openai-server` 使用：

```text
业务服务容器
  -> CLI mineru
  -> hybrid-http-client
  -> mineru-openai-server:30000
  -> vLLM 加载 VLM 模型
  -> NVIDIA GPU
```

和 `v0.1.3` 的区别：

| 项目 | v0.1.3 | v0.2.0 |
|---|---|---|
| 容器形态 | 单容器 | 双容器 |
| MinerU 调用方式 | 进程内 `do_parse` | CLI `mineru` |
| 默认后端 | `pipeline` | `hybrid-http-client` |
| GPU 模型进程 | 业务服务 Python 进程 | `mineru-openai-server` / vLLM |
| 核心模型目录 | `/models/pipeline` | `/models/pipeline` + `/models/vlm` |
| 输出结构 | pipeline 产物 | hybrid/VLM 产物，可能和 pipeline 不完全一致 |
| 原版升级边界 | 依赖内部 API | CLI/API 边界更清晰 |

## 4. 两套现有实现里的业务交互逻辑

无论是 `v0.1.3` 还是 `v0.2.0`，真正需要“拆过去”的交互逻辑基本一致。

### 4.1 业务交互逻辑清单

| 模块 | 当前职责 | MinerU 原生是否直接提供 |
|---|---|---|
| `/v1/process` | 业务任务提交接口 | 否 |
| `/v1/jobs/{job_id}` | 业务任务查询 | 原生有类似任务查询，但字段和语义不同 |
| `file_url` 下载 | 从业务 URL 拉 PDF | 否 |
| `callback_url` 回调 | 成功/失败通知业务系统 | 否 |
| `request_id` 透传 | 业务幂等、追踪 | 否 |
| Markdown 转 TXT | 业务额外产物 | 否 |
| ZIP 打包 | 统一交付包 | 原生可返回 ZIP，但流程和字段不同 |
| OSS / MinIO 上传 | 对象存储交付 | 否 |
| `zip_url` / `zip_storage_uri` | 回调字段约定 | 否 |
| 回调重试 | 投递保障 | 否 |
| 内存任务状态 | 当前简化状态机 | 原生有任务状态，但不能直接替代业务状态 |

### 4.2 推荐拆分方式

建议把业务能力拆成独立 adapter，不直接塞进 MinerU 原版核心代码。

推荐模块：

```text
api/
  process endpoint
  job query endpoint

job/
  job model
  status update
  background execution

mineru_client/
  PipelineDoParseClient      # 对应 v0.1.3
  CliMineruClient            # 对应 v0.2.0
  MineruApiClient            # 对接别人部署的 mineru-api
  OpenAIServerHybridClient   # 对接别人部署的 mineru-openai-server

artifact/
  markdown to txt
  prune artifacts
  package zip

storage/
  OSS uploader
  MinIO uploader

callback/
  success callback
  failure callback
  retry
```

推荐原则：

- 业务接口 `/v1/process` 尽量不变。
- 回调 payload 尽量不变。
- MinerU 原版服务保持原生职责。
- 通过 adapter 对接 CLI、`mineru-api` 或 `mineru-openai-server`。

## 5. 合并方式与工作量

这里的“合并”分几种情况，需要按目标部署形态估算。

### 5.1 基于 v0.1.3 当前服务器运行版继续融合

适用场景：

- 当前生产继续跑 `v0.1.3`。
- 模型目录已经挂载到服务器。
- 仍希望保持单容器 pipeline 形态。

工作量：

```text
4-7 人日
```

主要工作：

- 固化 `v0.1.3` 当前接口契约。
- 把业务交互逻辑从 `service/app.py` 拆成 adapter 模块。
- 保留 `PipelineDoParseClient`。
- 校准 `ModelSingleton`、`read_fn`、`do_parse` 和目标 MinerU 版本的兼容性。
- 回归 PDF 下载、pipeline 解析、TXT、ZIP、OSS/MinIO、回调。

风险：

- `do_parse` 是 MinerU 内部 Python API，后续合并原版时兼容性风险较高。
- 如果别人部署的是原版 `mineru-api`，这条路线还需要额外做 HTTP client 适配。

### 5.2 v0.1.3 业务交互逻辑拆到原版 mineru-api 前面

适用场景：

- 别人部署或准备部署原版 `mineru-api`。
- 我们不直接在业务服务进程里跑 `do_parse`。
- 我们保留 `/v1/process` 和回调逻辑。

目标链路：

```text
业务方
  -> adapter /v1/process
  -> 下载 file_url
  -> 调 mineru-api /file_parse 或 /tasks
  -> 获取结果
  -> TXT / ZIP
  -> OSS / MinIO
  -> callback_url
```

工作量：

```text
6-9 人日
```

主要工作：

- 新增 `MineruApiClient`。
- 把本地 PDF 上传给 `/file_parse` 或 `/tasks`。
- 做原生 `task_id` 和业务 `job_id/request_id` 映射。
- 拉取原生结果并适配现有 ZIP 结构。
- 保持当前成功/失败回调字段。
- 做异常、超时、结果保留时间的兜底。

收益：

- 业务层不再依赖 MinerU 内部 Python API。
- 原版 MinerU 可以独立升级。
- 更适合和别人部署的原版融合。

### 5.3 v0.1.3 升级到 v0.2.0 双容器 hybrid/VLM

适用场景：

- 希望从 pipeline 方案切到 VLM/hybrid 方案。
- 我们仍然自己部署模型和 GPU。

工作量：

```text
6-10 人日
```

主要工作：

- Docker 从单容器改成双容器。
- 引入 `mineru-openai-server`。
- 安装 `mineru[core,vllm,pipeline]`。
- 准备 `/models/vlm`。
- 将 `do_parse` 调用改为 CLI 或原生 API 调用。
- 增加 sidecar 健康检查。
- 验证 VLM/hybrid 产物结构和 pipeline 结果差异。

风险：

- 不是纯代码迁移，解析效果和产物结构可能变化。
- GPU 显存占用模型变化。
- 启动耗时、模型预热、健康检查都要重新验证。

### 5.4 v0.2.0 业务交互逻辑拆到原版 mineru-openai-server 前面

适用场景：

- 对方只提供 OpenAI 兼容 VLM 服务。
- 我们仍保留业务服务、MinerU CLI 和产物交付。

目标链路：

```text
业务方
  -> adapter /v1/process
  -> 下载 file_url
  -> mineru CLI -b hybrid-http-client
  -> 对方 mineru-openai-server
  -> 本地产物处理
  -> OSS / MinIO
  -> callback_url
```

工作量：

```text
3-5 人日
```

主要工作：

- 将 `MINERU_OPENAI_SERVER_URL` 改为对方地址。
- 确认 `MINERU_VL_MODEL_NAME`、API key、网络和超时。
- 保留现有下载、ZIP、上传、回调逻辑。
- 做 VLM 服务不可用、超时、非 2xx 的失败处理。

前提：

- 本地仍有 MinerU CLI、pipeline 依赖和模型目录。
- 对方服务模型版本和本地 MinerU 客户端兼容。

### 5.5 只把现版交互逻辑拆给别人原版项目

适用场景：

- 别人维护原版 MinerU 项目。
- 我们只提供业务交互逻辑。
- 对方要求融合进他们部署体系。

工作量：

```text
5-8 人日
```

要拆出的逻辑：

- `/v1/process`
- `/v1/jobs/{job_id}`
- `file_url` 下载
- `callback_url` 回调
- `request_id` 透传
- TXT 生成
- ZIP 打包
- OSS / MinIO 上传
- 成功/失败 payload
- 回调重试

建议交付形态：

```text
不要直接改 MinerU 核心
  -> 交付 adapter 服务
  -> adapter 调原版 MinerU CLI/API
  -> adapter 负责业务交互闭环
```

原因：

- 降低后续升级冲突。
- 保持原版 MinerU 职责清晰。
- 业务接口变化可由 adapter 吸收。

## 6. 工作量汇总

| 场景 | 预估工作量 | 说明 |
|---|---:|---|
| 基于 `v0.1.3` 当前服务器运行版继续融合 | 4-7 人日 | 保持 pipeline + do_parse，主要拆业务逻辑和整理结构 |
| `v0.1.3` 前面接原版 `mineru-api` | 6-9 人日 | 需要新增 HTTP client、任务映射、结果适配 |
| `v0.1.3` 升级到 `v0.2.0` 双容器 hybrid/VLM | 6-10 人日 | 部署和模型链路变化较大 |
| `v0.2.0` 接别人提供的 `mineru-openai-server` | 3-5 人日 | 主要改远端 VLM 地址和异常处理 |
| 只拆业务交互逻辑给别人原版项目 | 5-8 人日 | 推荐以 adapter 服务交付 |

推荐优先级：

1. 如果当前生产稳定，先以 `v0.1.3` 为基线整理 adapter。
2. 如果对方已有原版 `mineru-api`，优先做 `MineruApiClient`，不要继续依赖 `do_parse` 内部 API。
3. 如果目标是提升解析能力，再评估 `v0.2.0` 的 VLM/hybrid 迁移。
4. 无论哪条路线，业务方接口和回调 payload 尽量保持不变。

## 7. 风险点

### 7.1 任务状态

当前两套实现都使用进程内 `_jobs`：

```python
_jobs: dict[str, JobStatus] = {}
```

限制：

- 容器重启后任务状态丢失。
- 多容器之间不共享状态。
- 只能做短期查询，不适合作为业务权威状态源。

生产化建议：

- 业务库保存 `request_id`、`job_id`、状态、错误、结果地址。
- 回调按 `request_id` 或 `job_id` 幂等。
- 必要时引入 Redis / DB / MQ。

### 7.2 解析并发

当前两套实现都有 `_parse_lock`：

```text
接口层可以并发提交
核心解析阶段串行执行
```

这适合单 GPU 稳定运行，但不是高吞吐调度方案。

提升吞吐建议：

1. 多 GPU 多实例。
2. 上层队列。
3. `mineru-router`。
4. 调整 batch / 显存参数。

### 7.3 v0.1.3 的内部 API 依赖

`v0.1.3` 直接依赖：

- `ModelSingleton`
- `read_fn`
- `do_parse`

这些不是最稳定的外部接口。和原版长期融合时，建议逐步收敛到：

- CLI。
- `mineru-api`。
- `mineru-router`。

### 7.4 v0.2.0 的产物差异

`v0.2.0` 使用 VLM/hybrid 后，产物结构和识别结果可能与 `v0.1.3` pipeline 不完全一致。

迁移时需要重点回归：

- Markdown 文件位置。
- content list。
- 图片目录。
- 表格和公式。
- ZIP 内相对路径。
- 回调 payload。

## 8. 建议落地路径

建议按当前生产事实推进：

1. 以 `v0.1.3` 当前服务器运行版作为基线。
2. 先把业务交互逻辑整理成 adapter 文档和模块边界。
3. 明确后续融合目标：
   - 接对方 `mineru-api`。
   - 接对方 `mineru-openai-server`。
   - 我们自己升级到 `v0.2.0`。
4. 先保证 `/v1/process` 和回调 payload 不变。
5. 做一套 E2E：
   - 成功解析。
   - PDF 下载失败。
   - MinerU 解析失败。
   - OSS / MinIO 上传失败。
   - 回调失败和重试。
   - 中文文件名。
   - ZIP 解压结构。
6. 再决定是否从 `do_parse` 收敛到原生 `mineru-api`。

## 9. 参考

- 当前业务服务：[`service/app.py`](../../../service/app.py)
- 当前 Docker Compose：[`compose.yaml`](../../../compose.yaml)
- 当前镜像构建：[`docker/Dockerfile`](../../../docker/Dockerfile)
- 当前模型配置：[`docker/mineru.json`](../../../docker/mineru.json)
- 当前回调说明：[`CALLBACK_INTEGRATION_GUIDE.md`](../api-integration/CALLBACK_INTEGRATION_GUIDE.md)
- 当前业务任务说明：[`BUSINESS_TASK_MECHANISM_GUIDE.md`](../api-integration/BUSINESS_TASK_MECHANISM_GUIDE.md)
- MinerU 官方 CLI 文档：https://opendatalab.github.io/MinerU/zh/usage/cli_tools/
- MinerU 官方基础使用文档：https://opendatalab.github.io/MinerU/zh/usage/quick_usage/


curl -X POST "https://doc-parser.maas.com.cn/file_parse"      -H "accept: application/json"      -F "files=@HRYGGX-004.pdf"      -F "lang_list=ch"      -F "return_md=true"  3.1.1
