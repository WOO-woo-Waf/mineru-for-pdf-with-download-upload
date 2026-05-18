# MinerU Docker 构建、资源与 PDF 处理优化说明

本文基于当前项目实现，回答以下问题：

- Docker 镜像如何构建、实例如何创建、构建时下载了什么
- 模型文件如何挂载
- GPU 选择与自动分配机制
- 显存/CPU/内存限制及其影响
- PDF 处理路径、并行与性能优化方案

---

## 1. Docker 镜像构建过程

### 1.1 镜像构建的具体步骤

当前构建入口：

- `bash scripts/docker_build.sh`
- 底层执行：`docker compose -f compose.yaml build`

构建链路如下：

1. 读取 `.env`（若存在）
2. 选择 `BASE_IMAGE`（脚本支持多候选自动回退）
3. 按 `docker/Dockerfile` 构建镜像
4. 安装系统依赖（字体、图形库等）
5. 安装 Python 依赖（mineru、fastapi、uvicorn、oss2 等）
6. 可选安装 CUDA 版 torch（`ENABLE_CUDA_TORCH=1`）
7. 可选下载模型（`DOWNLOAD_MODELS_AT_BUILD=1` 时）
8. 生成运行目录并设置启动命令

### 1.2 实例是如何构建的

镜像 build 完成后，实例由以下命令创建并启动：

- `bash scripts/docker_start.sh`
- 底层执行：`docker compose -f compose.yaml up -d`

说明：

- `compose.yaml` 定义了容器名、端口、环境变量、挂载卷、GPU、CPU/内存限制。
- 每执行一次 `up -d`，会按照当前变量创建/更新一个容器实例。
- 多实例模式可通过自动 GPU 脚本启动（见第 3.3 节）。

### 1.3 构建过程中下载了哪些内容

构建时可能下载以下内容：

1. 基础镜像层（例如 `python:3.10-slim-bookworm`）
2. apt 软件包（字体、libgl、glib、xrender 等）
3. pip 包：
   - `mineru[pipeline]`
   - `transformers` 由 `mineru[pipeline]` 依赖自动安装
   - `fastapi`、`uvicorn[standard]`、`requests`、`oss2`、`loguru`
   - 可选：`torch torchvision torchaudio`
4. 模型文件（仅当 `DOWNLOAD_MODELS_AT_BUILD=1`）：
   - 执行 `mineru-models-download -s modelscope -m ${MINERU_MODEL_TYPE}`

默认推荐：`DOWNLOAD_MODELS_AT_BUILD=0`，不在构建期下载模型。

---

## 2. 模型文件挂载

### 2.1 运行时挂载方式

在 `compose.yaml` 中：

- `${MINERU_HOST_MODELS_DIR:-./models}:/models:ro`

含义：

- 左侧是宿主机模型目录（默认 `./models`）
- 右侧是容器内模型目录 `/models`
- `:ro` 表示只读挂载（降低误写风险）

### 2.2 配置步骤

1. 配置 `.env`：

```bash
MINERU_HOST_MODELS_DIR=./models
DOWNLOAD_MODELS_AT_BUILD=0
```

2. 将模型下载到宿主机：

```bash
bash scripts/prepare_host_models.sh
```

3. 构建并启动：

```bash
bash scripts/docker_build.sh
bash scripts/docker_start.sh
```

优点：

- 多实例共享同一份模型
- 镜像体积更小，构建更快
- 升级模型无需重建大镜像层

---

## 3. Docker 实例运行配置（GPU）

### 3.1 运行在哪张显卡如何确定

通过 `.env` 的 `GPU_ID` 控制，例如：

```bash
GPU_ID=0
```

在 `compose.yaml` 中映射为：

- `NVIDIA_VISIBLE_DEVICES=${GPU_ID}`

因此实例使用哪张卡，由 `GPU_ID` 决定。

### 3.2 是显卡直通还是其他方式

当前方式是 NVIDIA Container Runtime 的设备暴露机制：

- `gpus: all`
- `NVIDIA_VISIBLE_DEVICES` 再限制可见 GPU

可理解为“容器可使用宿主机 GPU 驱动能力”，不是虚拟 GPU 仿真。

### 3.3 自动选择显卡机制

项目新增脚本：

- `scripts/docker_start_auto_gpu.sh`

机制：

1. 调用 `nvidia-smi` 获取每张卡的：索引、总显存、已用显存、利用率
2. 按阈值筛选“空闲卡”：
   - `free_mem >= MIN_FREE_MEM_MB`
   - `util <= MAX_GPU_UTIL`
3. 按 `INSTANCE_COUNT` 启动多个实例
4. 每个实例自动设置：
   - `GPU_ID`
   - `SERVICE_PORT`（基于基准端口递增）
   - `MINERU_GPU_CONTAINER_NAME`
   - `COMPOSE_PROJECT_NAME`

示例：

```bash
INSTANCE_COUNT=2 MIN_FREE_MEM_MB=12000 MAX_GPU_UTIL=20 bash scripts/docker_start_auto_gpu.sh
```

---

## 4. 资源限制

### 4.1 显存足够/不足时如何限制

当前项目的显存控制是“应用层预算 + 批处理策略”，不是 Docker 硬限制：

- 你配置 `MINERU_VRAM_GB`
- 服务启动时将其写入 `MINERU_VIRTUAL_VRAM_SIZE`
- pipeline 根据该值推导 `batch_ratio`

典型映射逻辑（当前代码）：

- `gpu_memory >= 16` -> `batch_ratio = 16`
- `>= 12` -> `8`
- `>= 8` -> `4`
- `>= 6` -> `2`
- 其他 -> `1`

这会影响公式识别/OCR 检测等子流程 batch，进而影响吞吐与显存占用。

结论：

- 显存足够：可提高批大小，吞吐提升
- 显存不足：应降低 `MINERU_VRAM_GB` 或 `MINERU_MIN_BATCH_INFERENCE_SIZE`，减少 OOM 风险

### 4.2 CPU 和内存限制如何设置

在 `.env` + `compose.yaml`：

```bash
HOST_CPUS_LIMIT=16
HOST_MEM_LIMIT=128g
SHM_SIZE=16g
```

对应：

- `cpus: ${HOST_CPUS_LIMIT}`
- `mem_limit: ${HOST_MEM_LIMIT}`
- `shm_size: ${SHM_SIZE}`

### 4.3 这些限制的影响

1. 对构建阶段：
- 主要影响不大（构建在 Docker build 阶段，和运行时容器限制是两个上下文）
- 但磁盘与网络是构建瓶颈关键

2. 对运行阶段：
- GPU/显存预算影响批处理大小和稳定性
- CPU 限制影响 PDF 图像预处理、OCR 后处理、I/O 并发
- 内存和 shm 不足会导致性能下降或异常（尤其多页/大 PDF）

3. 对资源使用总体：
- 限制越紧：更稳态可控，但吞吐可能下降
- 限制越松：峰值更高，但更容易资源争用

说明：

- Docker Compose 不提供“显存硬上限”能力。
- 若要硬隔离显存，建议 MIG 或上层调度系统（如 K8s + GPU 调度策略）。

---

## 5. PDF 处理优化

### 5.1 解析 PDF 的处理路径

端到端处理链路：

1. `POST /v1/process` 提交任务（异步）
2. 下载 PDF 到工作目录
3. 调 `do_parse(...)` 进入 MinerU pipeline
4. pipeline 内执行：
   - PDF 页图像化
   - layout 检测
   - 公式检测（可选）
   - 公式识别（可选）
   - OCR 检测/识别
   - 表格识别（可选）
5. 产出 markdown
6. markdown 转 txt
7. 上传 OSS（原始解析产物 + TXT 打包 ZIP）
8. 回调业务系统

### 5.2 如何增加并行处理能力

当前默认行为：

- API 可并发接收任务
- 但单容器核心解析路径有全局锁，解析阶段串行

因此提升并发的推荐顺序：

1. 多 GPU 多实例（最有效）
2. 单 GPU 多实例（视显存余量）
3. 单实例调大 batch（受显存上限约束）

实践方案：

- 用 `scripts/docker_start_auto_gpu.sh` 按空闲卡启动多个实例
- 上层通过网关/Nginx/任务分发器按实例做负载均衡
- 长任务和短任务分队列，减少队头阻塞

### 5.3 如何提升 mineru 解析环节效率

优先级从高到低建议如下：

1. 多实例并行
- 每张卡一个实例（或根据显存做 1~2 实例/卡）

2. 合理调批
- `MINERU_MIN_BATCH_INFERENCE_SIZE`：如 128 -> 192 -> 256 逐级压测
- `MINERU_VRAM_GB` 与显存实际匹配，不要盲目设过大

3. 关闭高开销模块（若业务允许）
- `MINERU_FORMULA_ENABLE=false`
- `MINERU_TABLE_ENABLE=false`

4. I/O 优化
- 确保 PDF 下载源和 OSS 上传链路稳定低延迟
- 避免在解析节点做不必要中间文件读写

5. 容器资源匹配
- 给足 `HOST_CPUS_LIMIT`、`HOST_MEM_LIMIT`、`SHM_SIZE`
- 避免 CPU 成为 GPU 前置瓶颈

### 5.4 如何高效处理多个文件（可直接执行）

推荐最小配置：

```bash
# .env
DOWNLOAD_MODELS_AT_BUILD=0
MINERU_HOST_MODELS_DIR=./models
MINERU_VRAM_GB=16
MINERU_MIN_BATCH_INFERENCE_SIZE=128
HOST_CPUS_LIMIT=16
HOST_MEM_LIMIT=128g
SHM_SIZE=16g
INSTANCE_COUNT=2
MIN_FREE_MEM_MB=12000
MAX_GPU_UTIL=20
```

执行流程：

```bash
# 1) 宿主机准备模型
bash scripts/prepare_host_models.sh

# 2) 构建镜像
bash scripts/docker_build.sh

# 3) 按空闲 GPU 启动多实例
bash scripts/docker_start_auto_gpu.sh

# 4) 检查实例
curl http://127.0.0.1:18080/healthz
curl http://127.0.0.1:18081/healthz
```

并发提交建议：

- 客户端把多个 PDF 并发提交到不同实例端口
- 或由网关统一入口后按策略路由
- 每个任务用回调方式收结果，避免同步阻塞

---

## 6. 关键结论（给决策者）

1. 当前最佳实践是“模型宿主机挂载 + 镜像轻量化 + 多实例并行”。
2. 单实例内部解析阶段串行，真正提升吞吐应依赖多实例而非仅调大 batch。
3. `MINERU_VRAM_GB` 与 `MINERU_MIN_BATCH_INFERENCE_SIZE` 是性能/稳定性核心调参项。
4. Docker 可限制 CPU/内存，但显存硬限制需 MIG 或调度层能力。
5. 自动 GPU 分配已具备，可按空闲显存和利用率启停实例，实现较低运维成本的弹性并行。

---

## 7. 单实例大显存 vs 多实例（效率对比）

结论先行：

- 在你当前实现下，处理多个 PDF 时，通常多实例更快。
- 仅把单实例显存配很大，主要提升单任务吞吐，不会突破“单实例串行处理多个任务”的瓶颈。

原因：

1. 当前服务核心解析阶段有全局锁，单实例里多个任务会排队。
2. 增大显存会提高 batch 上限，但主要作用于单次解析过程，不等于多任务并行。
3. 多实例可让不同 PDF 在不同实例上同时执行，提升总吞吐。

建议：

- 目标是处理多个 PDF：优先多实例（每 GPU 1 实例起步）。
- 目标是缩短单个大 PDF 的耗时：适当提高 batch，并给足显存预算。

---

## 8. 并行 API 调用指南

### 8.1 并行调用会不会更快

- 调同一个单实例并行提交：提交更快，但解析阶段仍会排队，整体提速有限。
- 调多个实例并行提交：会明显更快（前提是 GPU 资源独立且实例健康）。

### 8.2 并行处理的具体实现方式

推荐两种：

1. 客户端分发（最简单）
- 客户端维护多个实例地址，如 18080、18081、18082。
- 并发提交时按轮询或最少连接策略分发到不同实例。

2. 网关负载均衡（生产推荐）
- Nginx/网关统一入口。
- upstream 指向多个 MinerU 实例。
- 客户端只调用一个入口地址。

### 8.3 并行处理接口是什么样

接口不需要改，仍是现有接口：

1. 提交任务
- POST /v1/process
- body:

{
   "file_url": "https://example.com/a.pdf",
   "callback_url": "https://your-system/callback/mineru",
   "request_id": "biz-001",
   "method": "auto",
   "lang": "ch"
}

2. 查询任务
- GET /v1/jobs/{job_id}

并行的本质是“同一接口并发调用 + 多实例分流”，而不是新增特殊并行接口。

### 8.4 客户端并行调用建议

1. 并发提交
- 使用线程池或异步 HTTP 客户端并发调用 POST /v1/process。

2. 结果获取
- 以 callback 为主（推荐），轮询 GET /v1/jobs/{job_id} 为辅。

3. 限流与重试
- 控制并发提交数，避免瞬时把单实例队列打满。
- 对网络错误做指数退避重试。

4. 实践脚本
- 项目内已有并发提交示例：scripts/concurrent_submit_demo.py
- 如使用多实例，可扩展为多 service 地址轮询分发。
