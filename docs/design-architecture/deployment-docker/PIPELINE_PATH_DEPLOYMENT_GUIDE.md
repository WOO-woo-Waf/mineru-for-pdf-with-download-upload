# MinerU docker 部署与启动

## 文档说明

实际模型路径：

- 宿主机模型目录：`/mnt/data2/delivery/models/mineru/pipeline`
- 仅使用 pipeline 模型，不使用 VLM


---


## 关键配置解释

当前 `docker/mineru.json` 内容：

```json
{
  "models-dir": {
    "pipeline": "/models/pipeline",
    "vlm": "/models/vlm"
  },
  "config_version": "1.3.0"
}
```

这意味着程序会从容器内以下路径找模型：

- pipeline：`/models/pipeline`
- vlm：`/models/vlm`

只要 pipeline 功能开启，`/models/pipeline` 可读可用即可运行。

---

## 单实例启动

适用前提：宿主机目录结构是：

- `/mnt/data2/delivery/models/mineru/pipeline`

也就是 pipeline 在 `mineru` 目录下。

### .env 设置

在项目根目录 `.env` 中设置：

```env
# 注意这里是父目录，不是 pipeline 子目录
MINERU_HOST_MODELS_DIR=/mnt/data2/delivery/models/mineru
DOWNLOAD_MODELS_AT_BUILD=0

GPU_ID=0
SERVICE_PORT=18080
MINERU_VRAM_GB=16
PRELOAD_MODELS_ON_START=true
```

### 3.2 启动

```bash
bash scripts/docker_start.sh
```

### 3.3 验证

```bash
curl http://127.0.0.1:18080/healthz
```

查看挂载是否正确：

```bash
docker exec -it mineru-gpu-callback-service-v0.1.3 sh -lc 'ls -lah /models; ls -lah /models/pipeline'
```

---

##  多实例启动建议（Docker）

###  多卡机器推荐：每卡一个实例

示例：两张卡，启动两个实例。

```bash
GPU_ID=0 SERVICE_PORT=18080 MINERU_GPU_CONTAINER_NAME=mineru-gpu-0 COMPOSE_PROJECT_NAME=mineru-g0 MINERU_HOST_MODELS_DIR=/mnt/data2/delivery/models/mineru docker compose -f compose.yaml up -d
GPU_ID=1 SERVICE_PORT=18081 MINERU_GPU_CONTAINER_NAME=mineru-gpu-1 COMPOSE_PROJECT_NAME=mineru-g1 MINERU_HOST_MODELS_DIR=/mnt/data2/delivery/models/mineru docker compose -f compose.yaml up -d
```

### 自动按空闲卡启动

在 `.env` 中设置：

```env
MINERU_HOST_MODELS_DIR=/mnt/data2/delivery/models/mineru
INSTANCE_COUNT=2
MIN_FREE_MEM_MB=12000
MAX_GPU_UTIL=30
PROJECT_PREFIX=mineru-gpu
```

启动：

```bash
bash scripts/docker_start_auto_gpu.sh
```

---

## Kubernetes 部署说明（GPU_ID 与多实例控制）

### 结论先说

- `GPU_ID` 确实是一个环境变量。
- 代码会读取 `GPU_ID`，并在存在时把设备从 `cuda` 改成 `cuda:{GPU_ID}`。
- 但在 Kubernetes 下，是否需要传这个值，要看你如何做 GPU 分配。
- 大多数 K8s 场景下，真正决定“这个 Pod 能看到哪张卡”的不是 `GPU_ID`，而是 GPU 资源申请和 NVIDIA 运行时注入的可见设备。

当前代码逻辑等价于：

```python
gpu_id = os.getenv("GPU_ID", "").strip()
if gpu_id:
    os.environ["MINERU_DEVICE_MODE"] = f"cuda:{gpu_id}"
    os.environ["MINERU_DEVICE"] = f"cuda:{gpu_id}"
```

也就是说：
- 不传 `GPU_ID` 时，程序会继续使用 `cuda`。
- 传了 `GPU_ID=0` 时，程序会显式使用 `cuda:0`。
- 传了 `GPU_ID=1` 时，程序会显式使用 `cuda:1`。

### 为什么你在 K8s 里看到 `gpu_id=None`

日志里出现：

- `gpu_id=None, device=cuda, raw_device=cuda`

这只说明 Pod 环境里没有设置 `GPU_ID`，不代表一定没有用到 GPU。

在 Kubernetes 中，如果你已经正确申请了 GPU 资源，例如：

```yaml
resources:
  limits:
    nvidia.com/gpu: 1
```

那么 NVIDIA Device Plugin 往往会把“分配给该 Pod 的 GPU”通过运行时注入为可见设备。此时：

- Pod 内通常只看得到分配给自己的那一张卡
- 程序直接用 `cuda` 或 `cuda:0` 就能工作
- 这时不一定需要传宿主机上的物理 GPU 编号

注意：K8s 中 Pod 里可见的 GPU 编号，和宿主机 `nvidia-smi` 看到的物理卡号，不一定是同一个编号语义。

最常见情况是：
- 宿主机物理卡可能是 GPU 3
- 但 Pod 内它是唯一可见卡，因此应用侧应使用 `cuda` 或 `cuda:0`

所以在 Kubernetes 中，`GPU_ID` 不应默认理解为“宿主机物理卡号”。

### Kubernetes 单实例推荐配置

推荐方式：每个 Pod 申请 1 张 GPU，由 K8s 和 NVIDIA Device Plugin 决定实际绑定哪张卡，应用内使用 `cuda` 或 `GPU_ID=0`。

示例：

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: mineru-gpu
spec:
  replicas: 1
  selector:
    matchLabels:
      app: mineru-gpu
  template:
    metadata:
      labels:
        app: mineru-gpu
    spec:
      containers:
        - name: mineru
          image: your-image:tag
          env:
            - name: MINERU_DEVICE
              value: cuda
            - name: MINERU_DEVICE_MODE
              value: cuda
            - name: MINERU_VRAM_GB
              value: "16"
            - name: PRELOAD_MODELS_ON_START
              value: "true"
          resources:
            limits:
              nvidia.com/gpu: 1
```

如果你希望日志里明确显示编号，也可以写：

```yaml
env:
  - name: GPU_ID
    value: "0"
```

但这里的 `0` 指的是“Pod 内可见设备的第 0 张”，不是宿主机物理卡号。

### Kubernetes 多实例推荐方式

推荐模式 1：每 Pod 1 GPU，多副本

- 每个 Pod 配置 `limits.nvidia.com/gpu: 1`
- 使用 `replicas` 或多个 Deployment 扩容
- 由调度器决定 Pod 落到哪台 GPU 节点、拿到哪张卡
- Pod 内统一使用 `cuda` 或 `GPU_ID=0`

这是最稳妥的方式，适合模型常驻、显存需求明确的服务。

示例：

```yaml
spec:
  replicas: 4
  template:
    spec:
      containers:
        - name: mineru
          resources:
            limits:
              nvidia.com/gpu: 1
```

推荐模式 2：每个 Deployment 绑定指定节点池

- 给 GPU 节点打标签，例如 `gpu-pool=mineru`
- 使用 `nodeSelector` 或 `nodeAffinity` 把服务调度到特定节点池
- 如需区分不同规格 GPU，可继续按节点标签做拆分

示例：

```yaml
spec:
  template:
    spec:
      nodeSelector:
        gpu-pool: mineru
```

推荐模式 3：按 GPU 型号或显存分层部署

- 一组实例跑 16G 卡
- 一组实例跑 24G/48G 卡
- 通过不同 Deployment + 不同 `MINERU_VRAM_GB` 控制行为

### 不推荐的方式

- 不推荐在 Kubernetes 中靠手工传 `GPU_ID=1/2/3` 来绑定宿主机物理卡。
- 原因是 Pod 内可见设备可能已经被运行时重映射，`cuda:1` 未必存在。
- 如果 Pod 只申请了 1 张卡，而你传 `GPU_ID=1`，应用可能会尝试访问不存在的第 2 张可见卡。

### 如果确实要在 Pod 中显式传 GPU_ID

只有在你非常确定容器内能看到多张卡，并且应用需要在这些“容器内可见卡”之间做选择时，才建议这样做。

例如：

```yaml
env:
  - name: GPU_ID
    value: "0"
  - name: MINERU_DEVICE
    value: cuda
  - name: MINERU_DEVICE_MODE
    value: cuda
```

这会让程序在启动时把设备改写成 `cuda:0`。

### 多实例调控建议

1. 调度层控制
- 通过 `resources.limits.nvidia.com/gpu` 控制每个 Pod 占用多少 GPU。
- 通过 `replicas` 控制实例数。
- 通过 `nodeSelector`、`nodeAffinity`、`taints/tolerations` 控制调度范围。

2. 应用层控制
- 通过 `MINERU_VRAM_GB` 控制应用层显存预算。
- 通过 `PRELOAD_MODELS_ON_START` 控制是否启动即预热模型。
- 多实例时建议统一模型目录挂载，避免每 Pod 各自下载模型。

3. 容量规划建议
- 若单实例常驻模型后显存接近上限，建议 1 Pod 对应 1 GPU。
- 若需要更细粒度共享，建议使用 MIG 或 GPU Sharing 方案，而不是单纯依赖 `GPU_ID`。

### 你当前场景的直接建议

如果你是在 Kubernetes 上部署多实例，优先按下面方式处理：

1. 在 Pod 资源里显式申请 GPU：

```yaml
resources:
  limits:
    nvidia.com/gpu: 1
```

2. 环境变量先用：

```yaml
env:
  - name: MINERU_DEVICE
    value: cuda
  - name: MINERU_DEVICE_MODE
    value: cuda
  - name: MINERU_VRAM_GB
    value: "16"
```

3. `GPU_ID` 可以不传；如果一定要传，优先传 `0`，不要直接传宿主机物理卡号。

4. 多实例扩容用 `replicas` 或多个 Deployment 控制，不要把 `GPU_ID` 当成主要调度手段。

