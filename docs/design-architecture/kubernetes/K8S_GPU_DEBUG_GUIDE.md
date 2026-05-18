# MinerU Kubernetes GPU 调试指南

本文用于排查以下问题：

- Pod 已启动，但宿主机 `nvidia-smi` 看不到该实例的 GPU 计算进程
- 日志显示 `device=cuda`，但实际上没有真正跑到 GPU
- 多实例部署后，不清楚 GPU 资源是否被正确分配

已知前提：镜像内 CUDA 版本正确。此时排查重点应放在 Kubernetes GPU 分配、容器运行时可见设备、应用启动参数与模型预热链路。

## 一句话结论

如果宿主机 `nvidia-smi` 看不到任何该 Pod 的 GPU 计算进程，最常见原因不是代码没写 `cuda`，而是下面四层里至少有一层没打通：

1. Kubernetes 没把 GPU 真正分配给 Pod
2. Pod 内没有看到可用 GPU 设备
3. 应用进程没有把运行设备落到 `cuda` 设备上
4. 当前阶段还没进入真正产生 GPU 计算负载的模型推理阶段

## 必看问题位置

### 1. 应用内 GPU 环境变量改写位置

程序会在 [service/app.py](service/app.py#L208) 读取 `GPU_ID`、`MINERU_DEVICE_MODE`、`MINERU_DEVICE`，并在有 `GPU_ID` 时把设备改写成 `cuda:{GPU_ID}`。

关键判断：

- 如果 `GPU_ID` 没传，程序会继续使用 `cuda`
- 如果 `GPU_ID=0`，程序会显式使用 `cuda:0`
- 在 Kubernetes 单卡 Pod 场景，通常应使用 `cuda` 或 `cuda:0`

### 2. 启动日志确认位置

启动日志输出位于 [service/app.py](service/app.py#L401)。

需要重点看这行日志：

```text
runtime ready: gpu_id=?, device=?, raw_device=?, vram=?, source=?
```

判定方法：

- `gpu_id=None, device=cuda, raw_device=cuda`：说明没传 `GPU_ID`，但应用配置希望使用 CUDA
- `gpu_id=0, device=cuda:0, raw_device=cuda:0`：说明应用明确落到第 0 张可见卡
- 如果这里出现 `cpu`，说明应用层已退回 CPU

注意：

- 这里显示 `cuda` 不等于 GPU 已真正分配成功
- 还必须继续验证 Pod 内是否真的可见 GPU

### 3. Docker 配置参考位置

Docker 版本的环境变量写法在 [compose.yaml](compose.yaml#L24) 到 [compose.yaml](compose.yaml#L36)。

其中：

- `GPU_ID`
- `NVIDIA_VISIBLE_DEVICES`
- `MINERU_DEVICE_MODE`
- `MINERU_DEVICE`

这些变量在 Docker Compose 下成立，但 Kubernetes 里真正控制 GPU 分配的是 `resources.limits.nvidia.com/gpu` 和 NVIDIA Device Plugin，不是仅靠环境变量。

## 排查顺序

按下面顺序查，不要跳步。

### 第 1 步：确认 Pod 是否真正申请了 GPU

执行：

```bash
kubectl get pod <pod-name> -o yaml
```

重点看容器配置里是否存在：

```yaml
resources:
  limits:
    nvidia.com/gpu: 1
```

结论：

- 有这项：Pod 具备申请 GPU 的前提
- 没这项：Pod 不会拿到 GPU，应用写 `cuda` 也没用

### 第 2 步：确认 Pod 是否被调度到 GPU 节点

执行：

```bash
kubectl describe pod <pod-name>
```

重点看：

- `Node:` 调度到了哪台节点
- `Limits:` 里是否有 `nvidia.com/gpu: 1`
- `Events:` 是否有 GPU 资源不足、调度失败、设备插件异常

结论：

- 如果没有调度到 GPU 节点，Pod 即使启动也用不上 GPU
- 如果事件里有 `Insufficient nvidia.com/gpu`，说明集群没有足够可分配 GPU

### 第 3 步：确认 Pod 内是否真的可见 GPU

进入容器：

```bash
kubectl exec -it <pod-name> -- sh
```

在容器内执行：

```bash
nvidia-smi
```

结论：

- 能正常输出 GPU 信息：说明 GPU 设备已注入到容器
- 报错或无 GPU：问题在 K8s / NVIDIA 运行时层，不在应用代码

### 第 4 步：确认 Python 运行时是否真正识别 CUDA

在容器内执行：

```bash
python -c "import torch; print('torch=', torch.__version__); print('cuda=', torch.version.cuda); print('available=', torch.cuda.is_available()); print('count=', torch.cuda.device_count())"
```

正确结果应接近：

```text
available= True
count= 1
```

结论：

- `available=False`：应用进程无法使用 CUDA，继续调业务参数没有意义
- `count=0`：容器里没有可见 GPU 设备
- `count=1`：单卡 Pod 场景正常，此时应用应使用 `cuda` 或 `cuda:0`

### 第 5 步：确认应用实际收到的环境变量

在容器内执行：

```bash
env | grep -E 'GPU_ID|MINERU_DEVICE|MINERU_DEVICE_MODE|CUDA|NVIDIA'
```

重点看：

- `GPU_ID`
- `MINERU_DEVICE`
- `MINERU_DEVICE_MODE`
- `NVIDIA_VISIBLE_DEVICES`

推荐判断：

- 单卡 Pod：`MINERU_DEVICE=cuda`，`MINERU_DEVICE_MODE=cuda`，`GPU_ID=0` 或不传
- 如果 Pod 里只可见 1 张卡，不要传 `GPU_ID=1/2/3`

### 第 6 步：确认应用是否走到模型预热阶段

查看日志：

```bash
kubectl logs <pod-name>
```

重点看是否出现：

```text
runtime ready: ...
model preload begin
DocAnalysis init, this may take some times......
```

结论：

- 如果只到 `runtime ready` 就失败，说明问题偏启动配置
- 如果能到 `model preload begin`，说明应用已经开始进入模型初始化
- 但即使进入了初始化，也未必已经产生明显 GPU 计算负载

### 第 7 步：用最小 CUDA 计算强制验证 GPU 计算

如果前几步都正常，再执行一个最小 CUDA 测试：

```bash
python -c "import torch; x=torch.randn(4096,4096,device='cuda'); y=torch.matmul(x,x); print(y.shape); print(torch.cuda.memory_allocated())"
```

然后立刻在宿主机执行：

```bash
nvidia-smi
```

结论：

- 能看到显存占用或计算进程：GPU 运行链路已打通
- 看不到：要么执行太快，要么根本没走到 CUDA

如果矩阵计算太快，可改大一些：

```bash
python -c "import torch, time; x=torch.randn(8192,8192,device='cuda'); y=torch.matmul(x,x); torch.cuda.synchronize(); time.sleep(20)"
```

## Kubernetes 推荐配置

### 单实例最小可用示例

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
            - name: GPU_ID
              value: "0"
            - name: MINERU_VRAM_GB
              value: "16"
            - name: PRELOAD_MODELS_ON_START
              value: "true"
          resources:
            limits:
              nvidia.com/gpu: 1
```

说明：

- `GPU_ID=0` 是 Pod 内可见卡的编号，不是宿主机物理卡号
- 如果不想显式传，也可以只保留 `MINERU_DEVICE=cuda`

### 多实例推荐方式

推荐方式：每个 Pod 申请 1 张 GPU，多副本扩容。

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

建议：

- 用 `replicas` 控制实例数
- 用 `nodeSelector` / `nodeAffinity` 控制落在哪些 GPU 节点
- 不要用手工指定宿主机物理卡号的方式做主调度

## 常见误区

### 误区 1：日志里写了 `device=cuda` 就说明已跑上 GPU

不对。`device=cuda` 只说明应用配置希望走 CUDA，不能证明容器已经拿到 GPU。

### 误区 2：宿主机 `nvidia-smi` 没看到进程，就一定是代码没用 GPU

不一定。也可能是：

- Pod 根本没申请 GPU
- 容器里没可见 GPU
- 还没执行到真正的推理负载
- GPU 计算时间太短，刚好没被观测到

### 误区 3：K8s 中 `GPU_ID=1` 就一定代表宿主机第 1 张卡

不对。Kubernetes + NVIDIA 运行时下，Pod 内 GPU 编号通常是“可见设备编号”，不一定等于宿主机物理卡号。

## 优先级最高的 3 个检查

如果你时间有限，先只查这 3 项：

1. `kubectl get pod <pod-name> -o yaml` 是否有 `nvidia.com/gpu: 1`
2. Pod 内 `nvidia-smi` 是否能正常输出
3. Pod 内 `torch.cuda.is_available()` 是否为 `True`

只要这三项里有任何一项不通过，问题就还在 GPU 资源链路，不在业务逻辑。

## 建议的排查结论模板

你可以按下面格式记录结果，方便后续定位：

```text
1. Pod resources.limits 是否包含 nvidia.com/gpu: 1
2. Pod 调度节点是否为 GPU 节点
3. Pod 内 nvidia-smi 是否正常
4. torch.cuda.is_available() 是否为 True
5. torch.cuda.device_count() 的值
6. 启动日志中的 runtime ready 行内容
7. 是否出现 model preload begin
8. 最小 CUDA 测试是否能看到显存/进程变化
```

如果以上 8 项结果明确，基本就能判断问题落在：

- K8s 调度层
- NVIDIA 运行时层
- 容器可见设备层
- 应用设备选择层
- 模型推理阶段