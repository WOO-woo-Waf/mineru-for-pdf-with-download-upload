# MinerU GPU 独立目录（全部文件在此）

本目录 `mineru-for-fujian` 是完整的 GPU 后端服务交付目录：包含后端服务、Docker、模型配置、对象存储上传与回调流程。

构建是“当前目录自包含”模式：`docker compose` 只使用 `mineru-for-fujian` 目录内文件，不依赖上级目录的其他项目。

详细对接文档见 [CALLBACK_INTEGRATION_GUIDE.md](docs/design-architecture/api-integration/CALLBACK_INTEGRATION_GUIDE.md)。

业务侧任务机制与接入建议见 [BUSINESS_TASK_MECHANISM_GUIDE.md](docs/design-architecture/api-integration/BUSINESS_TASK_MECHANISM_GUIDE.md)。

Docker 运行时配置详解见 [DOCKER_RUNTIME_CONFIG_GUIDE.md](docs/design-architecture/deployment-docker/DOCKER_RUNTIME_CONFIG_GUIDE.md)。

国内环境下的最新 VLM 模型下载、Docker 打包、启动与走通流程见 [MINERU_VLM_CN_DEPLOYMENT_GUIDE.md](docs/design-architecture/deployment-docker/MINERU_VLM_CN_DEPLOYMENT_GUIDE.md)。

## 1. 目标与能力

- 服务模式：常驻后端 API（FastAPI）
- 输入参数：`file_url`（PDF 链接）+ `callback_url`
- 处理流程：下载 PDF → MinerU 解析得到原始产物 → 生成额外 TXT → 按原相对路径打包 ZIP → 上传到 OSS/MinIO → 回调
- 回调结果：返回 `zip_url`（以及对应存储对象 URI）
- 模型模式：业务服务 + 本地 `mineru-openai-server` sidecar
  - 对外仍然只有当前 FastAPI 业务接口
  - 默认解析后端为 `hybrid-http-client`
  - VLM 模型默认使用 `OpenDataLab/MinerU2.5-Pro-2604-1.2B`
  - 通过 `MINERU_PARSE_BACKEND=pipeline` 可回退到旧的本地 pipeline 模式

## 2. 目录文件

- `service/app.py`：后端服务入口
- `docker/Dockerfile`：GPU 镜像构建（支持关闭构建期下载模型）
- `docker/mineru.json`：模型目录配置
- `compose.yaml`：容器编排
- `.env.example`：部署参数模板
- `scripts/docker_build.sh`：构建镜像
- `scripts/docker_start.sh`：启动服务
- `scripts/docker_start_auto_gpu.sh`：自动选择空闲 GPU 启动多实例
- `scripts/docker_stop.sh`：停止服务
- `scripts/download_mineru_models_cn.sh`：国内环境下载最新 MinerU 模型到指定目录
- `scripts/prepare_host_models.sh`：将模型下载到宿主机目录
- `scripts/install_service.sh`：systemd 开机自启
- `scripts/example_call.py`：调用示例代码（仅示例）
- `scripts/extract_result_zip.py`：下载或解压结果 ZIP 的示例脚本
- `docs/design-architecture/README.md`：设计、部署、集成和调研文档索引

## 3. 服务器必要条件（确保可运行）

- Linux 服务器，具备公网 IP（你已满足）
- Docker + Docker Compose v2
- NVIDIA 驱动可用（`nvidia-smi` 正常）
- 已安装 `nvidia-container-toolkit`
- 服务器可访问：PDF 源地址、OSS、回调地址
- 安全组/防火墙放通服务端口（默认 `18080`）

## 4. 显卡与显存配置（多卡机器指定单卡）

在 `.env` 中配置：

- `GPU_ID=0`
  - 多卡服务器中指定某一张卡运行
  - 通过 `NVIDIA_VISIBLE_DEVICES` 生效
- `MINERU_VRAM_GB=16`
  - 作为 MinerU 显存预算（应用层）
  - 控制批次和推理占用策略

说明：`MINERU_VRAM_GB` 是应用层上限策略，不是驱动层硬隔离。若需要硬隔离，请使用 MIG 或调度层独占。

## 4.1 宿主机资源限制策略（按你的要求）

- 保留宿主机资源限制，并给较大默认值
- GPU 相关：
  - 指定显卡：`GPU_ID`
  - 显存预算：`MINERU_VRAM_GB`
- 宿主机资源默认：
  - `HOST_CPUS_LIMIT=16`
  - `HOST_MEM_LIMIT=128g`
  - `SHM_SIZE=16g`

## 5. 模型下载与配置

### 5.1 下载方式

推荐方式：模型放在宿主机，再挂载到容器 `/models`。这样可显著降低镜像体积和构建耗时。

默认配置：

- `DOWNLOAD_MODELS_AT_BUILD=0`（构建阶段不下载模型）
- `MINERU_HOST_MODELS_DIR=./models`（宿主机模型目录，挂载到容器 `/models`）
- `MINERU_MODEL_DOWNLOAD_SOURCE=modelscope`（国内默认从 ModelScope 下载）
- `MINERU_VL_MODEL_NAME=OpenDataLab/MinerU2.5-Pro-2604-1.2B`

如需下载到宿主机，执行：

```bash
bash scripts/prepare_host_models.sh
```

如需兼容旧模式（构建镜像时下载模型），设置：

- `DOWNLOAD_MODELS_AT_BUILD=1`

- 国内场景默认走 ModelScope，也可以通过 `HF_ENDPOINT` 或离线拷贝切换到 Hugging Face 镜像
- 默认同时准备 `/models/pipeline` 与 `/models/vlm`
- `/models/vlm` 默认固定为 `MinerU2.5-Pro-2604-1.2B`

### 5.2 模型配置文件

`docker/mineru.json` 用于模型目录配置，服务运行时通过环境变量 `MINERU_TOOLS_CONFIG_JSON=/root/mineru.json` 指定。

## 6. 存储切换说明

### 6.1 目标

镜像只打一次，后续不需要因为存储类型变化重新打镜像。

服务同时内置了阿里云 OSS 和 MinIO 两套上传能力。部署时只需要修改 `.env` 里的环境变量，然后重启容器，就可以决定当前是用 OSS 还是 MinIO。

切换开关只有一个：

- `STORAGE_TYPE=aliyun-oss`
- `STORAGE_TYPE=minio-s3`

### 6.2 切换规则

当 `STORAGE_TYPE=aliyun-oss` 时，服务读取以下环境变量：

- `ALIYUN_OSS_ENDPOINT`
- `ALIYUN_OSS_INTERNAL_ENDPOINT`
- `ALIYUN_OSS_BUCKET_NAME`
- `ALIYUN_OSS_ACCESS_KEY_ID`
- `ALIYUN_OSS_ACCESS_KEY_SECRET`
- `ALIYUN_OSS_REGION`
- `ALIYUN_OSS_TENANT_PATH_PREFIX`
- `ALIYUN_OSS_SIGNED_URL_EXPIRE`

当 `STORAGE_TYPE=minio-s3` 时，服务读取以下环境变量：

- `MINIO_ENDPOINT`
- `MINIO_ACCESS_KEY`
- `MINIO_SECRET_KEY`
- `MINIO_BUCKET_NAME`
- `MINIO_REGION`
- `MINIO_TENANT_PATH_PREFIX`
- `MINIO_SECURE`
- `MINIO_PRESIGNED_URL_EXPIRATION`

两种模式共用：

- `STORAGE_TENANT_ID`
- `STORAGE_USER_ID`

### 6.3 推荐配置方式

阿里云 OSS：

```env
STORAGE_TYPE=aliyun-oss
STORAGE_TENANT_ID=0
STORAGE_USER_ID=

ALIYUN_OSS_ENDPOINT=oss-cn-beijing.aliyuncs.com
ALIYUN_OSS_INTERNAL_ENDPOINT=oss-cn-beijing-internal.aliyuncs.com
ALIYUN_OSS_BUCKET_NAME=fujian-public
ALIYUN_OSS_ACCESS_KEY_ID=your-ak
ALIYUN_OSS_ACCESS_KEY_SECRET=your-sk
ALIYUN_OSS_REGION=cn-beijing
ALIYUN_OSS_TENANT_PATH_PREFIX=tenant/
ALIYUN_OSS_SIGNED_URL_EXPIRE=86400
```

MinIO：

```env
STORAGE_TYPE=minio-s3
STORAGE_TENANT_ID=0
STORAGE_USER_ID=

MINIO_ENDPOINT=http://39.103.56.106:9000
MINIO_ACCESS_KEY=minioadmin
MINIO_SECRET_KEY=your-secret
MINIO_BUCKET_NAME=fujian-public
MINIO_REGION=us-east-1
MINIO_TENANT_PATH_PREFIX=tenant/
MINIO_SECURE=false
MINIO_PRESIGNED_URL_EXPIRATION=3600
```

### 6.4 切换动作

切换存储时不需要重建镜像，只需要：

1. 修改 `.env` 中的 `STORAGE_TYPE` 和对应连接参数
2. 重启容器使新环境变量生效

示例：

```bash
bash scripts/docker_stop.sh
bash scripts/docker_start.sh
```

如果你在当前机器上已经构建过 v0.1.3，这一步不会重新构建镜像，只是基于同一个镜像重新起容器。

### 6.5 对象路径规则

两种存储都使用同一套对象 key 规则：

`tenant/{租户ID}/{年月}/{用户ID}/{文件名}_{uuid}{后缀}`

示例：

`tenant/0/2026-03//诉讼材料_7b6f...c2.md`

如果需要用户级目录，设置：

- `STORAGE_USER_ID=12345`

示例会变成：

`tenant/0/2026-03/12345/诉讼材料_7b6f...c2.md`

### 6.6 为什么现在能做到“镜像只打一次”

因为镜像里已经同时包含了：

- 阿里云 OSS SDK：`oss2`
- MinIO SDK：`minio`

所以构建阶段一次打包即可，运行阶段只通过环境变量决定使用哪个上传器。

## 7. API 与回调协议

### 7.1 健康检查

- `GET /healthz`

### 7.2 提交任务

- `POST /v1/process`

请求体示例：

```json
{
  "file_url": "https://example.com/a.pdf",
  "callback_url": "https://your-system/callback/mineru",
  "request_id": "biz-001",
  "method": "auto",
  "lang": "ch",
  "dump_middle_json": true,
  "dump_model_output": true,
  "dump_orig_pdf": true,
  "dump_content_list": true
}
```

这些产物控制参数都可以不传；不传时默认导出全部产物并统一打包上传。

返回示例：

```json
{
  "job_id": "<uuid>",
  "status": "queued"
}
```

### 7.3 查询任务

- `GET /v1/jobs/{job_id}`

### 7.4 成功回调

```json
{
  "job_id": "...",
  "request_id": "biz-001",
  "status": "succeeded",
  "storage_type": "aliyun-oss",
  "zip_url": "https://...",
  "zip_storage_uri": "oss://bucket/path/file.zip",
  "zip_oss_uri": "oss://bucket/path/file.zip",
  "finished_at": "..."
}
```

链接说明（你问的“有几种下载链接”）：

- `zip_url`：当前存储后端生成的 ZIP 可下载签名 URL
- `zip_storage_uri`：标准化后的对象标识。OSS 模式下为 `oss://...`，MinIO 模式下为 `s3://...`
- `zip_oss_uri`：兼容旧字段，值等同于 `zip_storage_uri`

所以现在是一个下载链接 + 一个对象标识：

1. `zip_url`：直接下载 ZIP
2. `zip_storage_uri`：给系统内部二次处理/鉴权

### 7.6 回调 URL 的具体逻辑（详细讲解）

`callback_url` 是“由调用方提供”的接收地址，流程如下：

1. 调用方请求 `POST /v1/process`，提交 `file_url` 和 `callback_url`
2. 服务异步执行任务（下载 PDF → 解析原始产物，默认导出 md/txt 以及各类 JSON → 保持相对路径打 ZIP → 上传到当前选中的存储）
3. 任务成功后，服务 `POST callback_url`，回传 `zip_url` 与对应对象 URI
4. 任务失败后，服务同样 `POST callback_url`，回传 `status=failed` 和错误信息
5. 回调失败会重试，重试参数由 `.env` 中 `CALLBACK_RETRIES` 与 `CALLBACK_TIMEOUT_SECONDS` 控制

建议：

- 回调接口按 `job_id` 做幂等处理（避免重复消费）
- 回调接口返回 2xx 代表已接收
- 记录回调 payload 便于排错

### 7.5 失败回调

```json
{
  "job_id": "...",
  "request_id": "biz-001",
  "status": "failed",
  "error": "错误信息",
  "finished_at": "..."
}
```

## 8. 完整部署流程（从零到可调用）

### 第一步：准备配置

```bash
# 进入 README 所在目录
cd ./mineru-for-fujian
cp .env.example .env
```

编辑 `.env`，至少填好：

- `GPU_ID`
- `MINERU_VRAM_GB=16`
- `MINERU_PARSE_BACKEND=hybrid-http-client`
- `MINERU_VL_MODEL_NAME=OpenDataLab/MinerU2.5-Pro-2604-1.2B`
- `OSS_ENDPOINT`
- `OSS_BUCKET`
- `OSS_ACCESS_KEY_ID`
- `OSS_ACCESS_KEY_SECRET`

### 第二步：准备宿主机模型（推荐）

```bash
bash scripts/prepare_host_models.sh
```

### 第三步：构建镜像

```bash
bash scripts/docker_build.sh
```

说明：

- 默认不会在镜像构建阶段下载模型（镜像更小，构建更快）。
- 镜像内会同时包含业务服务与 `mineru-openai-server` 的运行环境。
- 构建脚本已内置 BASE_IMAGE 自动回退逻辑：
  - 先尝试 `.env` 的 `BASE_IMAGE`
  - 再尝试本机 `mineru-pipeline-cpu:latest`（若存在）
  - 再尝试多个公网镜像源

### 第四步：启动服务

```bash
bash scripts/docker_start.sh
```

### 第五步：本机检查

```bash
curl http://127.0.0.1:18080/healthz
```

说明：

- `healthz` 在 `hybrid-http-client` 模式下会额外检查本地 `mineru-openai-server` sidecar 是否已就绪。
- 如需回退旧模式，可设置：

```bash
MINERU_PARSE_BACKEND=pipeline
MINERU_DEVICE_MODE=cuda
MINERU_DEVICE=cuda
```

### 第六步：本地电脑通过公网访问

假设公网 IP 为 `X.X.X.X`：

```bash
curl http://X.X.X.X:18080/healthz
```

若失败，检查安全组/防火墙端口是否放通 `18080`。

## 9. 如何启动 Docker（你要求的完整说明）

以下命令默认在当前目录 `./mineru-for-fujian` 中执行。

- 启动：`bash scripts/docker_start.sh`
- 停止：`bash scripts/docker_stop.sh`
- 重建并启动：先 `bash scripts/docker_stop.sh`，再 `bash scripts/docker_build.sh && bash scripts/docker_start.sh`
- 自动分配空闲 GPU 启动（支持多实例）：`bash scripts/docker_start_auto_gpu.sh`
- 开机自启：`sudo bash scripts/install_service.sh`

## 9.1 Python 运行说明（不改底层）

- 服务仍使用 Docker 内 `uvicorn service.app:app --workers 1` 运行
- 不需要在宿主机额外安装 Python 环境
- Python 依赖在镜像构建中完成安装

## 9.2 并发、batch 与性能参数

- 服务 API 层支持并发提交：`POST /v1/process` 会异步入队。
- 当前单容器内，核心解析阶段通过 `_parse_lock` 串行执行，避免模型并发争抢显存。
- Pipeline 内部仍有批处理：
  - `MINERU_MIN_BATCH_INFERENCE_SIZE` 控制页级分批大小（默认 128）
  - `MINERU_VRAM_GB` 会映射为 `MINERU_VIRTUAL_VRAM_SIZE`，进一步影响 `batch_ratio`
- 显存越大，通常可支撑更高 batch，从而提高吞吐；但超过阈值后收益会下降，且 OOM 风险上升。

建议调参顺序：

1. 先固定 `GPU_ID` 和 `MINERU_VRAM_GB`
2. 再逐步上调 `MINERU_MIN_BATCH_INFERENCE_SIZE`（如 128 -> 192 -> 256）
3. 观察延迟与显存峰值，找到稳定点

如果要提升总体吞吐，优先采用“多实例 + 多 GPU”，而不是无限增大单实例 batch。

## 9.3 GPU/CPU/内存限制配置说明

- GPU 选择：`GPU_ID`（写入 `NVIDIA_VISIBLE_DEVICES`）
- 显存预算（应用层）：`MINERU_VRAM_GB`
- CPU 限制：`HOST_CPUS_LIMIT`
- 内存限制：`HOST_MEM_LIMIT`
- 共享内存：`SHM_SIZE`

注意：

- Docker 默认不提供“按空闲显存自动分配硬限制”的原生能力。
- `scripts/docker_start_auto_gpu.sh` 是基于 `nvidia-smi` 的启发式自动调度：按空闲显存与利用率筛选 GPU，再启动实例。
- 真正硬隔离显存需要 MIG 或上层调度系统（K8s + device plugin / 调度器）。

## 10. 国内镜像与依赖来源

当前默认：

- 基础镜像：`python:3.10-slim-bookworm`（可在 `.env` 覆盖为你内网可达镜像）
- apt：阿里云 Debian 镜像
- pip：阿里云 PyPI 镜像
- 模型：ModelScope（国内）

如你的阿里云镜像命名空间不同，修改 `.env` 中 `BASE_IMAGE` 即可。

## 11. CPU 服务说明

本目录仅为 GPU 服务。CPU 服务与旧流程不在此目录修改范围内，保持原样。

## 12. 使用示例代码

目录内提供示例：`scripts/example_call.py`

示例作用：

- 启动一个本地回调接收服务
- 提交任务到 GPU 后端
- 查询任务状态

示例命令：

```bash
# 1) 本地启动回调接收服务（示例）
python3 scripts/example_call.py run-callback --host 0.0.0.0 --port 9000

# 2) 提交任务（另开终端）
python3 scripts/example_call.py submit \
  --service http://YOUR_SERVER_PUBLIC_IP:18080 \
  --file-url "https://example.com/your.pdf" \
  --callback-url "http://YOUR_CALLBACK_PUBLIC_IP:9000/callback/mineru" \
  --request-id "biz-20260226-001" \
  --method auto \
  --lang ch

# 3) 查询状态
python3 scripts/example_call.py status \
  --service http://YOUR_SERVER_PUBLIC_IP:18080 \
  --job-id "<提交后返回的job_id>"
```

结果 ZIP 下载与解压示例：

```bash
python3 scripts/extract_result_zip.py \
  --zip-url "https://example.com/result.zip" \
  --output-dir ./result_unpacked
```

若 ZIP 已在本地：

```bash
python3 scripts/extract_result_zip.py \
  --zip-file ./result.zip \
  --output-dir ./result_unpacked
```

## 13. 使用时的具体方法（详细）

1. 配置参数
  - `cp .env.example .env`
  - 填写 `GPU_ID`、`MINERU_VRAM_GB`
  - 选择 `STORAGE_TYPE=aliyun-oss` 或 `STORAGE_TYPE=minio-s3`
  - 填写对应的存储参数
2. 构建镜像（含模型下载）
  - `bash scripts/docker_build.sh`
3. 启动服务
  - `bash scripts/docker_start.sh`
4. 验证服务
  - `curl http://127.0.0.1:18080/healthz`
5. 提交任务
  - 调用 `POST /v1/process`
6. 接收回调
  - 你的 `callback_url` 接口接收回调 JSON
7. 下载并解压结果
  - 使用回调中的 `zip_url` 直接下载
  - 使用 `scripts/extract_result_zip.py` 或任意 ZIP 工具解压

## 15. 存储配置修改步骤与验证方法

### 15.1 修改步骤

1. 编辑 `.env`
  - 先设置 `STORAGE_TYPE`
  - 如果是 OSS，填写 `ALIYUN_OSS_*`
  - 如果是 MinIO，填写 `MINIO_*`
  - 共用路径参数：`STORAGE_TENANT_ID=0`、`STORAGE_USER_ID=`
2. 重新启动服务
  - `bash scripts/docker_stop.sh`
  - `bash scripts/docker_start.sh`
3. 发起一次任务
  - 调 `POST /v1/process`

### 15.2 验证方法

看回调 payload：

- `storage_type`
- `zip_storage_uri`
- `zip_oss_uri`

确认其路径是否符合：

- `tenant/0/{年月}/{用户ID}/{文件名}_{uuid}{后缀}`

看下载是否正常：

- 用 `zip_url` 直接浏览器或 `curl -L` 下载
- 解压后确认原始解析产物与新增 TXT 的相对路径保持不变

## 14. 关于“是不是两套链接”的结论

- 对于本版本结果，只返回一份 ZIP：
  - 下载链接：`zip_url`
  - 对象标识：`zip_storage_uri`
- 兼容旧字段：`zip_oss_uri`
- 真正用于下载的是 `*_url`
- 真正推荐给后端系统做二次处理的是 `*_storage_uri`
