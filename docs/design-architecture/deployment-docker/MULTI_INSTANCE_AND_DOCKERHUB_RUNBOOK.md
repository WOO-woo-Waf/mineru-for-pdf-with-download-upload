# MinerU 多实例、K8S 与 Docker Hub 操作手册

本文基于“保持解析代码不变、接口不变”的前提，回答以下问题：

1. MinerU 启动时是否自动分配 GPU
2. 如何通过 Docker 启动服务与构建镜像
3. 模型文件如何使用绝对路径挂载
4. 如何面向 K8S 做多实例部署
5. 如何推送镜像到 Docker Hub

## 1. 结论先行（与你的问题直接对应）

### 1.1 MinerU 会自动分配 GPU 吗？

结论：MinerU 本身不做“全机自动选卡调度”。

- 单实例默认通过 `GPU_ID` / `NVIDIA_VISIBLE_DEVICES` 绑定 GPU。
- 你可以用现有自动脚本做启发式选卡（按空闲显存和利用率）。
- 在 K8S 场景中，推荐把“自动分配”交给 K8S 调度层和 NVIDIA device plugin，而不是在应用层做硬编码。

### 1.2 可以只给一个实例设显存预算，然后自动找可用 GPU 吗？

结论：可以“近似实现”，但不是 Docker 原生硬显存调度。

- `MINERU_VRAM_GB` 是应用层预算参数，会影响批处理策略。
- 自动找 GPU 可通过现有脚本或 K8S 调度策略实现。
- Docker Compose 不能按“显存剩余”直接硬约束调度容器。

### 1.3 保持解析代码和接口不变可行吗？

可行。当前流程可直接按环境变量和 Docker 启动命令配置，不要求修改解析逻辑和 API 路由。

## 2. 现状检查结论

### 1.1 与需求匹配项

1. 多实例运行能力：已具备
- `scripts/docker_start_auto_gpu.sh` 可根据空闲 GPU 启动多个实例。
- 每个实例会自动设置不同端口、容器名、compose project。

2. 模型挂载能力：已具备
- `compose.yaml` 挂载 `/models`，来源为 `MINERU_HOST_MODELS_DIR`。
- 挂载方式是只读：`${MINERU_HOST_MODELS_DIR}:/models:ro`。

3. GPU 控制能力：已具备
- `GPU_ID` -> `NVIDIA_VISIBLE_DEVICES`。
- 实例可绑定指定卡。

4. 显存预算控制：已具备（应用层）
- `MINERU_VRAM_GB` 会影响 MinerU 的虚拟显存预算和批处理策略。
- 注意这不是 Docker 的硬显存限制。

5. CPU/内存限制：已具备
- `HOST_CPUS_LIMIT`、`HOST_MEM_LIMIT`、`SHM_SIZE` 已在 compose 生效。

### 1.2 需要注意的点

1. 模型“指定路径”必须使用绝对路径
- 你应在 `.env` 中将 `MINERU_HOST_MODELS_DIR` 设置为绝对路径，例如：
  - `/data/models/mineru`

2. 显存硬限制
- Docker Compose 无法直接给单容器设置硬显存上限。
- 当前是应用层预算策略，不是驱动层硬隔离。

3. API 并行能力
- 当前 `service/app.py` 仍是 `_parse_lock` 串行解析模式。
- 多任务吞吐建议优先通过多实例扩展。

## 3. Docker 启动服务（不改代码）

你可以用脚本，也可以直接用 Docker 命令。以下给出“命令优先”的方式。

### 3.1 准备 .env（核心）

重点是模型目录必须绝对路径：

```bash
MINERU_HOST_MODELS_DIR=/data/models/mineru
DOWNLOAD_MODELS_AT_BUILD=0

GPU_ID=0
MINERU_VRAM_GB=16
MINERU_MIN_BATCH_INFERENCE_SIZE=128

HOST_CPUS_LIMIT=16
HOST_MEM_LIMIT=128g
SHM_SIZE=16g
```

说明：

- 绝对路径由 `MINERU_HOST_MODELS_DIR` 指定，容器中会挂载到 `/models`。
- 资源限制和 GPU 绑定均通过环境变量生效。

### 3.2 启动单实例

```bash
docker compose -f compose.yaml up -d
```

或使用现有脚本：

```bash
bash scripts/docker_start.sh
```

### 3.3 启动多实例

方式 A（推荐，自动选卡）：

```bash
bash scripts/docker_start_auto_gpu.sh
```

方式 B（手工指定卡，适合精确控制）：

```bash
GPU_ID=0 SERVICE_PORT=18080 MINERU_GPU_CONTAINER_NAME=mineru-gpu-0 COMPOSE_PROJECT_NAME=mineru-g0 docker compose -f compose.yaml up -d
GPU_ID=1 SERVICE_PORT=18081 MINERU_GPU_CONTAINER_NAME=mineru-gpu-1 COMPOSE_PROJECT_NAME=mineru-g1 docker compose -f compose.yaml up -d
```

### 3.4 验证

```bash
curl http://127.0.0.1:18080/healthz
curl http://127.0.0.1:18081/healthz
```

## 4. 项目构建（不改代码）

### 4.1 构建镜像

```bash
docker compose -f compose.yaml build
```

或使用现有脚本（带基础镜像回退逻辑）：

```bash
bash scripts/docker_build.sh
```

### 4.2 模型文件绝对路径存放

建议在 GPU 机器提前准备目录：

```bash
mkdir -p /data/models/mineru
```

并在 `.env` 设置：

```bash
MINERU_HOST_MODELS_DIR=/data/models/mineru
```

如果需要下载模型到该目录，执行：

```bash
bash scripts/prepare_host_models.sh
```

## 5. K8S 部署注意事项（你后续迁移重点）

### 5.1 推荐职责边界

1. MinerU 应用层：负责解析、回调、业务参数。
2. K8S 调度层：负责 Pod 放到哪张 GPU、起多少副本、资源配额。

### 5.2 GPU 分配建议

在 K8S 中建议使用：

1. NVIDIA device plugin（标准 GPU 资源暴露）。
2. Pod 资源请求/限制（如 `nvidia.com/gpu: 1`）。
3. 节点标签 + 节点亲和（把特定工作负载放到指定 GPU 节点池）。

说明：

- 你可以继续用 `MINERU_VRAM_GB` 做应用预算。
- 真正的 GPU 设备分配应交给 K8S，不建议在应用内实现复杂调度。

### 5.3 多实例策略

1. 每个 Pod 绑定 1 张 GPU（最稳妥）。
2. 按吞吐目标横向扩容 Pod（HPA/手工扩容均可）。
3. 入口层（Ingress/网关）做负载分发，API 保持不变。

### 2.1 配置 .env（关键）

示例（请按你的机器修改）：

```bash
# 镜像与容器
MINERU_GPU_IMAGE_NAME=mineru-gpu-callback-service:v0.1.3
MINERU_GPU_CONTAINER_NAME=mineru-gpu-callback-service-v0.1.3

# 模型路径（绝对路径）
MINERU_HOST_MODELS_DIR=/data/models/mineru
DOWNLOAD_MODELS_AT_BUILD=0

# 端口起点
SERVICE_PORT=18080

# GPU 和预算
GPU_ID=0
MINERU_VRAM_GB=16
MINERU_MIN_BATCH_INFERENCE_SIZE=128

# 资源限制
HOST_CPUS_LIMIT=16
HOST_MEM_LIMIT=128g
SHM_SIZE=16g

# 自动选卡脚本参数
INSTANCE_COUNT=2
MIN_FREE_MEM_MB=12000
MAX_GPU_UTIL=20
PROJECT_PREFIX=mineru-gpu
```

### 2.2 准备模型到绝对路径

```bash
mkdir -p /data/models/mineru
bash scripts/prepare_host_models.sh
```

如果你已经有模型，确保目录结构在 `/data/models/mineru` 下可被 MinerU 正确识别。

### 2.3 构建镜像

```bash
bash scripts/docker_build.sh
```

### 2.4 启动多实例

自动选空闲 GPU 并启动：

```bash
bash scripts/docker_start_auto_gpu.sh
```

查看实例：

```bash
docker ps --format 'table {{.Names}}\t{{.Ports}}\t{{.Status}}' | grep mineru-gpu-callback-service-g
```

健康检查（按端口）：

```bash
curl http://127.0.0.1:18080/healthz
curl http://127.0.0.1:18081/healthz
```

## 6. 显卡与显存控制说明

1. 指定实例跑哪张卡
- 通过 `GPU_ID` 设置
- compose 中会写入 `NVIDIA_VISIBLE_DEVICES`

2. 自动选卡策略
- `scripts/docker_start_auto_gpu.sh` 读取 `nvidia-smi`
- 以空闲显存和利用率筛选 GPU
- 按 `INSTANCE_COUNT` 启动

3. 显存占用控制
- `MINERU_VRAM_GB`：应用层预算
- `MINERU_MIN_BATCH_INFERENCE_SIZE`：影响批处理和吞吐

建议：

1. 先每卡 1 实例
2. 批量压测后再尝试每卡 2 实例
3. 出现 OOM 就下调 `MINERU_VRAM_GB` 或批次参数

## 7. 镜像推送到 Docker Hub

### 4.1 配置 .env 推送参数

```bash
DOCKERHUB_NAMESPACE=your_name
DOCKERHUB_REPO=mineru-gpu-callback-service
DOCKERHUB_TAG=v1.0.0
```

### 4.2 登录并推送

```bash
docker login
bash scripts/docker_push.sh
```

脚本会：

1. 检查本地镜像是否存在
2. 执行 tag
3. 执行 push

## 8. 端到端执行清单

按顺序执行：

1. 配置 `.env`（尤其绝对路径、GPU、资源、Hub 参数）
2. `bash scripts/prepare_host_models.sh`
3. `bash scripts/docker_build.sh`
4. `bash scripts/docker_start_auto_gpu.sh`
5. `curl /healthz` 检查实例
6. `docker login && bash scripts/docker_push.sh`

## 9. 从下载模型到推送 Hub 的完整命令流程

以下流程保持当前代码和接口不变，只通过环境变量和 Docker 命令完成。

### 9.1 配置环境变量

先准备 `.env`，重点配置绝对路径模型目录和 Docker Hub 参数：

```bash
cp .env.example .env
```

建议至少写入：

```bash
MINERU_HOST_MODELS_DIR=/data1/models/mineru
DOWNLOAD_MODELS_AT_BUILD=0
MINERU_MODEL_TYPE=pipeline

MINERU_GPU_IMAGE_NAME=mineru-gpu-callback-service:v0.1.3

DOCKERHUB_NAMESPACE=your_name
DOCKERHUB_REPO=mineru-gpu-callback-service
DOCKERHUB_TAG=v1.0.0
```

### 9.2 用 Docker 下载模型到宿主机绝对路径

```bash
bash scripts/prepare_host_models.sh
```

等价过程如下：

```bash
docker run --rm \
  -e PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple \
  -e MINERU_MODEL_SOURCE=modelscope \
  -v /data1/models/mineru:/models \
  python:3.10-slim-bookworm \
  /bin/sh -lc "set -eux; \
    python -m pip install -U pip setuptools wheel -i 'https://mirrors.aliyun.com/pypi/simple' --trusted-host mirrors.aliyun.com; \
    python -m pip install 'mineru[pipeline]' -i 'https://mirrors.aliyun.com/pypi/simple' --trusted-host mirrors.aliyun.com; \
    mineru-models-download -s modelscope -m 'pipeline'"
```

### 9.3 构建镜像

```bash
bash scripts/docker_build.sh
```

或直接：

```bash
docker compose -f compose.yaml build
```

### 9.4 启动服务

单实例：

```bash
bash scripts/docker_start.sh
```

多实例：

```bash
bash scripts/docker_start_auto_gpu.sh
```

### 9.5 登录并推送 Docker Hub

```bash
docker login
bash scripts/docker_push.sh
```

如果你不想用脚本，也可以手工执行：

```bash
docker tag mineru-gpu-callback-service:v0.1.3 your_name/mineru-gpu-callback-service:v0.1.3
docker push your_name/mineru-gpu-callback-service:v0.1.3
```

## 10. Docker 会把东西下载到哪里

这里要区分三类数据：

### 10.1 模型文件下载到哪里

模型文件不会进镜像层，而是会下载到你设置的宿主机绝对路径：

```bash
MINERU_HOST_MODELS_DIR=/data1/models/mineru
```

如果你设置的是 `/data1/models/mineru`，那模型就落在 `data1` 盘。

### 10.2 Docker 镜像层、构建缓存、容器可写层在哪里

这些通常放在 Docker 的数据根目录（Docker Root Dir）下。

默认常见位置：

- `/var/lib/docker`

但你的机器不一定是这个值，准确值应在目标机器执行：

```bash
docker info | grep 'Docker Root Dir'
```

或：

```bash
docker info --format '{{.DockerRootDir}}'
```

如果 Docker Root Dir 在 `data2` 对应挂载盘上，那镜像层和构建缓存就主要占 `data2`；如果还在系统默认目录，就主要占系统盘或该目录所在盘。

### 10.3 任务运行时产生的临时文件在哪里

当前项目会把工作目录挂载到：

- `${MINERU_JOB_WORK_DIR}:/work/jobs`

因此临时下载的 PDF、解析输出、中间结果，最终落在宿主机的 `MINERU_JOB_WORK_DIR` 指定目录。

如果你把它设成绝对路径，例如：

```bash
MINERU_JOB_WORK_DIR=/data2/mineru/jobs
```

那运行时临时文件就会占用 `data2` 盘。

## 11. 会占用什么资源

### 11.1 下载模型阶段

主要占用：

1. 网络带宽
2. 宿主机模型目录磁盘空间
3. 少量 CPU 和内存
4. 少量 Docker 临时层缓存

特点：

- GPU 基本不参与
- 主要是拉 Python 镜像、安装依赖、下载模型文件

### 11.2 构建镜像阶段

主要占用：

1. Docker 镜像层空间
2. Docker build 缓存空间
3. 网络带宽（拉基础镜像、pip 包）
4. CPU 和内存

特点：

- 如果 `DOWNLOAD_MODELS_AT_BUILD=0`，镜像不会内置模型，镜像体积会明显更小。

### 11.3 运行服务阶段

主要占用：

1. GPU 显存
2. GPU 计算资源
3. 宿主机 CPU
4. 宿主机内存
5. `MINERU_JOB_WORK_DIR` 指定目录磁盘空间
6. `/data1/models/mineru` 之类模型目录的长期磁盘空间

## 12. data1 / data2 如何规划更合理

如果你有两个盘，推荐这样分：

1. `data1` 放模型文件
- 例如：`/data1/models/mineru`

2. `data2` 放运行时任务目录
- 例如：`/data2/mineru/jobs`

3. Docker Root Dir 单独评估
- 如果镜像构建很多、缓存很大，建议把 Docker Root Dir 迁到容量更大的盘。

推荐示例：

```bash
MINERU_HOST_MODELS_DIR=/data1/models/mineru
MINERU_JOB_WORK_DIR=/data2/mineru/jobs
```

## 9. 风险与排障

1. 没有空闲 GPU
- 降低 `MIN_FREE_MEM_MB` 或放宽 `MAX_GPU_UTIL`

2. 模型找不到
- 检查 `MINERU_HOST_MODELS_DIR` 是否绝对路径且目录真实存在
- 检查容器内是否可见：`docker exec <container> ls -la /models`

3. 推送失败
- 检查是否 `docker login`
- 检查 `DOCKERHUB_NAMESPACE/REPO/TAG` 是否正确

4. 性能不达预期
- 优先多实例扩展，再调整批处理参数
- 观察 GPU 显存、GPU 利用率、CPU 使用率是否存在瓶颈
