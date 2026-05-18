# MinerU VLM 国内部署与打包指南

本文面向当前仓库的交付与运维场景，覆盖以下内容：

- 在 Linux 机器上从国内可访问源下载 MinerU 最新 VLM 所需模型
- 在不把模型打进镜像的前提下构建最小化 Docker 镜像
- 启动业务服务、加载 sidecar 模型服务、完成预加载与健康检查
- 走通从请求接收、解析、打包 ZIP、上传、回调的完整链路
- 记录与旧版 `pipeline + 进程内 do_parse` 方案的差异

## 1. 当前方案概览

当前项目默认方案不是把 VLM 模型直接集成到业务进程里，而是采用双服务结构：

1. `mineru-gpu-callback-service`
   - 对外提供 `POST /v1/process`
   - 负责下载 PDF、调用 MinerU、生成 TXT、压缩全部产物、上传存储、发送回调
2. `mineru-openai-server`
   - 提供 OpenAI 兼容的 VLM 服务
   - 由业务服务通过 `hybrid-http-client` 调用

默认关键配置：

- `MINERU_PARSE_BACKEND=hybrid-http-client`
- `MINERU_VL_MODEL_NAME=OpenDataLab/MinerU2.5-Pro-2604-1.2B`
- `MINERU_MODEL_DOWNLOAD_SOURCE=modelscope`

这样做的目的有两个：

- 镜像尽量小：模型不打进镜像，只挂载宿主机目录
- 下载不重复：模型和缓存都落在宿主机，后续构建和重启不再重复下载

## 2. 与旧方案的区别

旧方案：

- 单容器
- 业务服务进程内直接调用 `do_parse`
- 主要依赖 `pipeline` 模型
- 模型预热发生在 Python 进程内

新方案：

- 双容器：业务服务 + `mineru-openai-server` sidecar
- 默认走 `hybrid-http-client`
- 主 VLM 模型升级为 `MinerU2.5-Pro-2604-1.2B`
- 业务服务通过 CLI 调用 `mineru`
- 解析目录中的所有产物统一打成 ZIP 上传
- 支持通过请求参数裁剪部分 JSON 产物，但默认全部导出

对下游最重要的变化：

- `VLM 2.5` 的结构化输出与旧 `pipeline` 结构不完全兼容
- `3.0+` 新增 `content_list_v2.json`
- JSON 产物仍然存在，但字段结构需要按新版 MinerU 文档重新适配

## 3. 推荐目录规划

建议在 Linux 宿主机上固定目录，例如：

```bash
/srv/mineru/
├── app/                # 当前项目代码
├── models/             # 宿主机模型目录
│   ├── pipeline/
│   ├── vlm/
│   └── .cache/
└── jobs/               # 任务临时目录
```

对应 `.env` 建议：

```bash
MINERU_HOST_MODELS_DIR=/srv/mineru/models
MINERU_JOB_WORK_DIR=/srv/mineru/jobs
```

## 4. 前置条件

宿主机需要满足：

- Linux
- Docker Engine + Docker Compose v2
- `nvidia-smi` 正常
- 已安装 `nvidia-container-toolkit`
- 能访问：
  - `modelscope.cn`
  - 你的对象存储
  - 业务回调地址

## 5. 国内模型下载脚本

仓库新增了脚本：

- `scripts/download_mineru_models_cn.sh`

特点：

- 默认从 `ModelScope` 下载
- 默认使用国内镜像 `registry.cn-hangzhou.aliyuncs.com/dockerhub/library/python:3.10-slim-bookworm`
- 默认使用阿里云 pip 源
- 模型文件下载到你指定的宿主机目录
- 同时持久化 Hugging Face / ModelScope 缓存目录，避免重复下载
- 如果目标目录里已有模型文件，默认跳过

### 5.1 最常用命令

```bash
bash scripts/download_mineru_models_cn.sh \
  --models-dir /srv/mineru/models
```

### 5.2 仅下载 VLM

```bash
bash scripts/download_mineru_models_cn.sh \
  --models-dir /srv/mineru/models \
  --skip-pipeline
```

### 5.3 强制重新下载

```bash
bash scripts/download_mineru_models_cn.sh \
  --models-dir /srv/mineru/models \
  --force
```

### 5.4 指定其他模型源或镜像

```bash
bash scripts/download_mineru_models_cn.sh \
  --models-dir /srv/mineru/models \
  --source modelscope \
  --python-image docker.m.daocloud.io/library/python:3.10-slim-bookworm \
  --pip-index-url https://mirrors.aliyun.com/pypi/simple
```

### 5.5 通过 `.env` 使用包装脚本

如果你已经配置好 `.env`，直接执行：

```bash
bash scripts/prepare_host_models.sh
```

它会自动读取：

- `MINERU_HOST_MODELS_DIR`
- `MINERU_MODEL_DOWNLOAD_SOURCE`
- `MINERU_VL_MODEL_NAME`
- `PIP_INDEX_URL`

## 6. 下载后目录校验

期望至少看到：

```bash
/srv/mineru/models/pipeline
/srv/mineru/models/vlm
/srv/mineru/models/download-manifest.json
```

如果要快速看结果：

```bash
find /srv/mineru/models -maxdepth 3 | sort
cat /srv/mineru/models/download-manifest.json
```

## 7. 推荐的 `.env` 配置

至少确认以下变量：

```bash
MINERU_HOST_MODELS_DIR=/srv/mineru/models
MINERU_JOB_WORK_DIR=/srv/mineru/jobs
SERVICE_PORT=18080

GPU_ID=0
MINERU_PARSE_BACKEND=hybrid-http-client
MINERU_OPENAI_SERVER_URL=http://mineru-openai-server:30000
MINERU_OPENAI_SERVER_PORT=30000
MINERU_OPENAI_SERVER_ENGINE=vllm
MINERU_OPENAI_SERVER_ARGS=--trust-remote-code --max-model-len 16384
MINERU_VL_MODEL_NAME=OpenDataLab/MinerU2.5-Pro-2604-1.2B
MINERU_MODEL_DOWNLOAD_SOURCE=modelscope

PRELOAD_MODELS_ON_START=true
MINERU_LOCAL_API_STARTUP_TIMEOUT_SECONDS=300

BASE_IMAGE=registry.cn-hangzhou.aliyuncs.com/dockerhub/library/python:3.10-slim-bookworm
PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple
TORCH_INDEX_URL=https://download.pytorch.org/whl/cu124
DOWNLOAD_MODELS_AT_BUILD=0
```

## 8. 为什么这样能让镜像更小

核心原则：

1. `DOWNLOAD_MODELS_AT_BUILD=0`
   - 构建镜像时不下载模型
2. 模型统一挂载宿主机目录
   - `MINERU_HOST_MODELS_DIR:/models:ro`
3. 构建阶段只安装运行依赖，不携带模型权重
4. 启动阶段用 `docker compose up -d --no-build`
   - 避免误触发重新构建

所以镜像体积主要由：

- Python 基础镜像
- `mineru` 依赖
- `torch/vllm` 依赖

决定，而不会把 `pipeline` 和 `vlm` 权重打进去。

## 9. 国内环境构建镜像

当前仓库的 `scripts/docker_build.sh` 已内置国内优先策略：

1. 优先使用 `.env` 里的 `BASE_IMAGE`
2. 再尝试本地已有镜像
3. 再按顺序尝试国内可访问源

默认构建命令：

```bash
bash scripts/docker_build.sh
```

构建阶段会使用：

- 国内 Python 基础镜像
- 阿里云 pip 镜像
- `mineru[core,vllm,pipeline]`

注意：

- 推荐始终保持 `DOWNLOAD_MODELS_AT_BUILD=0`
- 如果改成 `1`，虽然也能构建，但会拉长构建时间并显著增大镜像层体积

## 10. 启动流程

启动命令：

```bash
bash scripts/docker_start.sh
```

等价于：

```bash
docker compose -f compose.yaml up -d --no-build
```

启动后流程如下：

1. `mineru-openai-server` 先启动
2. `vllm` 加载 `MinerU2.5-Pro-2604-1.2B`
3. sidecar 健康检查访问 `/v1/models`
4. 业务服务启动
5. 业务服务在 `startup` 中等待 sidecar 可用
6. `GET /healthz` 返回成功后，表示对外服务可接收请求

## 11. 加载模型与预加载说明

### 11.1 sidecar 的模型加载

`mineru-openai-server` 启动命令来自 `compose.yaml`：

```bash
mineru-openai-server \
  --host 0.0.0.0 \
  --port 30000 \
  --engine vllm \
  --trust-remote-code \
  --max-model-len 16384
```

它负责真正加载 VLM 权重。

### 11.2 业务服务的预加载行为

业务服务启动时不会自己把 VLM 权重再加载一遍，而是：

1. 读取 `MINERU_PARSE_BACKEND`
2. 如果是 `*-http-client`
3. 则等待 `MINERU_OPENAI_SERVER_URL` 健康
4. sidecar 就绪后才对外提供服务

这就是当前项目中的“预加载”语义：

- VLM 权重由 sidecar 启动时加载
- 业务服务负责等待 sidecar ready

### 11.3 健康检查

```bash
curl http://127.0.0.1:18080/healthz
```

若成功，返回里会包含当前 backend。

## 12. 接收服务到回调的完整链路

### 12.1 提交任务

```bash
curl -X POST "http://127.0.0.1:18080/v1/process" \
  -H "Content-Type: application/json" \
  -d '{
    "file_url": "https://example.com/demo.pdf",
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

### 12.2 业务服务内部流程

1. 接收 `POST /v1/process`
2. 生成 `job_id`
3. 异步下载 PDF 到 `JOB_WORK_ROOT`
4. 调用：

```bash
mineru -p <pdf> -o <parse_dir> -b hybrid-http-client -u http://mineru-openai-server:30000
```

5. 生成 `txt`
6. 按请求参数决定是否保留部分 JSON 产物
7. 将解析目录全部文件打成 ZIP
8. 上传 OSS / MinIO
9. 回调业务系统

### 12.3 回调成功结果

结果里至少包含：

- `zip_url`
- `zip_storage_uri`
- `zip_oss_uri`

## 13. 产物策略

默认情况下会导出并打包：

- `md`
- `txt`
- `model.json`
- `middle.json`
- `content_list.json`
- `content_list_v2.json`
- 以及 MinerU 生成的其他解析目录文件

如果调用方传：

- `dump_middle_json=false`
- `dump_model_output=false`
- `dump_orig_pdf=false`
- `dump_content_list=false`

则业务服务会在压缩前裁剪对应文件。

## 14. 最小体积与不重复下载的推荐实践

推荐始终遵循下面这套组合：

1. 模型提前下载到宿主机
2. `DOWNLOAD_MODELS_AT_BUILD=0`
3. `MINERU_HOST_MODELS_DIR` 指向固定目录
4. 使用 `scripts/download_mineru_models_cn.sh`，保留 `.cache`
5. 服务启动时使用 `scripts/docker_start.sh`
6. 不用 `docker compose up --build`

这样可以同时满足：

- 镜像构建快
- 镜像层小
- 模型只下载一次
- 重启不重复下载
- 发布版本时只重建代码镜像，不动模型目录

## 15. 一套推荐的上线顺序

### 第一步：准备目录

```bash
mkdir -p /srv/mineru/app /srv/mineru/models /srv/mineru/jobs
```

### 第二步：下载模型

```bash
cd /srv/mineru/app
bash scripts/download_mineru_models_cn.sh --models-dir /srv/mineru/models
```

### 第三步：配置 `.env`

```bash
cp .env.example .env
```

重点确认：

- 模型目录
- 任务目录
- 端口
- GPU
- OSS/MinIO

### 第四步：构建镜像

```bash
bash scripts/docker_build.sh
```

### 第五步：启动服务

```bash
bash scripts/docker_start.sh
```

### 第六步：检查

```bash
curl http://127.0.0.1:18080/healthz
docker compose -f compose.yaml ps
```

### 第七步：提交测试任务

```bash
curl -X POST "http://127.0.0.1:18080/v1/process" \
  -H "Content-Type: application/json" \
  -d '{
    "file_url": "https://example.com/demo.pdf",
    "callback_url": "https://your-system.example.com/callback/mineru",
    "request_id": "smoke-test-001"
  }'
```

## 16. 常见问题

### 16.1 为什么不建议把模型打进镜像

因为：

- 镜像体积会大很多
- 构建耗时会明显增加
- 每次发版都可能重复下载模型
- 镜像层缓存失效时成本很高

### 16.2 为什么宿主机目录里还要保留 `.cache`

因为下载脚本在容器里执行，若不持久化缓存：

- 重新下载时无法复用已存在的 ModelScope / HF 缓存
- 首次下载失败后重试成本更高

### 16.3 什么时候需要 `--force`

仅在以下情况使用：

- 模型目录损坏
- 你要明确刷新到最新远端快照
- 你怀疑目录内容不完整

平时不要加 `--force`。
