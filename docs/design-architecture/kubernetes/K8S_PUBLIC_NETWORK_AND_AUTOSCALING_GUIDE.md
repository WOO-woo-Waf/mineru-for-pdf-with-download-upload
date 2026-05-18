# MinerU K8S 公网访问、YAML 修改与扩缩容指南

本文基于你当前这份 Kubernetes 部署配置，回答 4 个直接问题：

1. 只在 Kuboard 或 YAML 编辑界面里改 Deployment，能不能修复“容器访问不到公网”
2. 你现在这份 YAML 哪些地方会影响公网访问、稳定性和多实例部署
3. Kubernetes 里的 Pod、副本、Deployment、Service、Ingress、HPA 分别是什么意思
4. 后面如果要多实例和自动伸缩，当前项目结构哪些能直接做，哪些不能直接做

## 1. 先给结论

### 1.1 只改当前工作负载 YAML，能不能修好公网访问

结论：有可能，但不是所有情况都能靠这一份 YAML 修好。

分两类看：

1. 如果问题是这个 Pod 的 DNS 配置或网络模式不合适
- 可以通过修改 Deployment 里的 `dnsPolicy`、`dnsConfig`、`hostNetwork` 来绕过或修复。

2. 如果问题是整个集群的 CoreDNS、NodeLocal DNS、节点出网、NAT、路由或防火墙异常
- 只改这一份业务 YAML 不够，必须让集群管理员处理。

你当前容器里已经验证过：

- `curl` 解析不了外部域名
- `/etc/resolv.conf` 指向 `169.254.25.10`

这说明问题首先落在 DNS 解析链路，不是应用代码逻辑。

### 1.2 你这份 YAML 里最值得立即调整的项

按优先级排序：

1. 去掉 `hostNetwork: true`
2. 不再使用 `ClusterFirstWithHostNet`
3. 临时兜底时显式指定 `dnsPolicy: None` 和 `dnsConfig.nameservers`
4. 不要固定 `nodeName: worker-05`，改成 `nodeSelector` 或 `nodeAffinity`
5. 不要继续依赖单机 `hostPath` 作为多节点扩容基础

### 1.3 后面想做多实例和自动伸缩，当前项目的关键限制

当前服务不适合直接做“真正意义上的无感自动伸缩”，原因不是 K8S 本身，而是应用当前是“单 Pod 内存态”。

任务状态存在进程内字典 `_jobs` 中，定义见 [service/app.py](service/app.py#L132)。

提交任务后，后台处理通过 FastAPI `BackgroundTasks` 在当前 Pod 内执行，入口见 [service/app.py](service/app.py#L422)。

查询任务 `GET /v1/jobs/{job_id}` 也是只查当前 Pod 内存，见 [service/app.py](service/app.py#L442)。

这会带来 3 个直接后果：

1. 多副本后，`POST /v1/process` 打到 Pod A，`GET /v1/jobs/{job_id}` 打到 Pod B，会返回 404。
2. Pod 被缩容或重建时，内存中的任务状态会丢。
3. 背景任务运行中如果 Pod 被杀掉，任务可能中断，且没有统一队列接管。

所以：

- 现在可以做“多副本接流量”，但不适合依赖当前 `GET /v1/jobs/{job_id}` 做全局查询。
- 现在可以做“手工扩副本”，但不建议直接上 HPA 自动伸缩。
- 真要上自动伸缩，先要把任务状态和任务执行从单 Pod 内存里拆出来。

## 2. Kubernetes 常见概念解释

### 2.1 Pod 是什么

Pod 是 Kubernetes 里最小的调度单元。

你可以简单理解为：

- 一个 Pod 就是一组一起运行、一起调度、共享网络命名空间和存储挂载的容器。
- 你这个项目当前的一个实例，实质上就是一个 Pod 里的一个容器。

### 2.2 副本是什么

副本就是“同样配置的 Pod 要同时跑几个”。

例如：

- `replicas: 1` 表示只跑 1 个 Pod
- `replicas: 3` 表示跑 3 个 Pod

副本数增加，本质上是横向扩容。

### 2.3 Deployment 是什么

Deployment 是“管理 Pod 副本”的控制器。

它负责：

- 保证 Pod 数量维持在你声明的副本数
- 镜像升级时做滚动发布
- Pod 挂掉后自动拉起新 Pod

所以你平时改的大多数业务 YAML，核心就是在改 Deployment。

### 2.4 Service 是什么

Service 是 Pod 前面的稳定访问入口。

因为 Pod IP 会变，Service 给你一个稳定的虚拟 IP 和端口，把流量转发到后面的 Pod。

你现在的 Service：

- 名字是 `mineru`
- 把请求转发到带标签 `k8s.kuboard.cn/name: mineru` 的 Pod

### 2.5 Ingress 是什么

Ingress 是七层 HTTP/HTTPS 路由规则。

它负责把域名和路径路由到某个 Service。你现在的规则是：

- 域名 `mineru.delivery.maas.com.cn`
- 路由到 Service `mineru:18080`

### 2.6 HPA 是什么

HPA 是 Horizontal Pod Autoscaler，横向自动伸缩。

作用是：

- 根据 CPU、内存或自定义指标，自动修改 Deployment 的 `replicas`

但 HPA 只会决定“起几个 Pod”，不会帮你解决：

- 任务状态共享
- 长任务不中断
- GPU 负载指标是否合理

## 3. 你当前这份 YAML 的问题点

下面这些是和你当前部署直接相关的。

### 3.1 `hostNetwork: true` 不适合你现在的场景

你当前 Deployment 里配置了：

```yaml
hostNetwork: true
dnsPolicy: ClusterFirstWithHostNet
```

影响：

1. Pod 直接使用宿主机网络命名空间。
2. 这个 Pod 监听 `18080`，等同于直接占用宿主机 `18080`。
3. 同一台节点上无法再安全起多个相同端口的副本。
4. Service 和 Pod 网络模型被部分绕开，排障会更绕。

对你后续扩容的影响尤其明显：

- 如果同一节点上再调度一个同样的 Pod，它也要监听 `18080`，会冲突。
- 这和“后面要多个实例”是直接矛盾的。

结论：

- 除非你有明确需求必须使用宿主机网络，否则建议去掉。

### 3.2 `ClusterFirstWithHostNet` 仍然依赖集群 DNS

这不是“直接走宿主机公网 DNS”。

这意味着：

- 你的 Pod 仍然优先使用集群 DNS 解析服务名和外部域名。
- 如果 CoreDNS、NodeLocal DNS 或节点上的 DNS 转发有问题，外网解析仍然失败。

### 3.3 `nodeName: worker-05` 会卡死调度

当前你把 Pod 强制绑死在 `worker-05` 上。

问题：

1. 这个节点出网有问题时，Pod 没有调度回旋空间。
2. 这个节点 GPU 满了，无法自动分流到其他 GPU 节点。
3. 扩容时，如果还想起新副本，也会被这个字段卡住。

建议：

- 不要写死 `nodeName`
- 用 `nodeSelector` 或 `nodeAffinity` 选择 GPU 节点池

### 3.4 `hostPath` 让多节点扩容变难

当前模型目录挂载方式是：

```yaml
hostPath:
  path: /mnt/data2/delivery/models/mineru
```

这意味着：

- Pod 只能依赖某台节点本地目录
- 如果调度到另一台节点，但那台节点没有同路径同内容，Pod 就启动不了或模型不完整

如果后面要多节点扩容，推荐方案是：

1. 每个 GPU 节点都准备相同目录和相同模型文件
2. 或者改为 PVC / Local PV / 分布式存储

### 3.5 只配置了 `startupProbe`，还缺少 `readinessProbe` 和 `livenessProbe`

当前只有启动探针，缺少：

1. 就绪探针：让 Ingress/Service 只把流量打给已就绪 Pod
2. 存活探针：进程卡死时能自动重启

对于需要加载模型的服务，这两项很有价值。

## 4. 只在 Kuboard 里改 YAML，建议怎么改

下面分为两套策略：

1. 临时止血版：目标是先尽快绕过 DNS 问题
2. 推荐稳定版：目标是兼顾后续多实例和维护性

### 4.1 临时止血版 Deployment

适用场景：

- 你怀疑是当前 Pod 的 DNS 解析链路有问题
- 你先想让这个服务恢复出公网能力
- 你接受这是绕过方案，不是集群根治

关键思路：

- 去掉 `hostNetwork`
- 直接在 Pod 里写公网 DNS

示例：

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: mineru
  namespace: delivery
spec:
  replicas: 1
  selector:
    matchLabels:
      k8s.kuboard.cn/name: mineru
  template:
    metadata:
      labels:
        k8s.kuboard.cn/name: mineru
    spec:
      dnsPolicy: None
      dnsConfig:
        nameservers:
          - 223.5.5.5
          - 114.114.114.114
        searches:
          - delivery.svc.cluster.local
          - svc.cluster.local
          - cluster.local
        options:
          - name: ndots
            value: "5"
      containers:
        - name: mineru
          image: harbor-operation.maas.com.cn/zskj/delivery/common/server/mineru-gpu-callback-service:v0.1.3
          imagePullPolicy: IfNotPresent
          env:
            - name: GPU_ID
              value: "0"
            - name: MINERU_DEVICE_MODE
              value: cuda
            - name: MINERU_DEVICE
              value: cuda
            - name: MINERU_MODEL_SOURCE
              value: local
            - name: MINERU_DEFAULT_LANG
              value: ch
            - name: PRELOAD_MODELS_ON_START
              value: "true"
          ports:
            - containerPort: 18080
          resources:
            requests:
              cpu: "4"
              memory: 16Gi
            limits:
              cpu: "8"
              memory: 32Gi
              nvidia.com/gpu: "1"
          startupProbe:
            httpGet:
              path: /healthz
              port: 18080
            initialDelaySeconds: 60
            periodSeconds: 10
            timeoutSeconds: 1
            failureThreshold: 12
          readinessProbe:
            httpGet:
              path: /healthz
              port: 18080
            initialDelaySeconds: 5
            periodSeconds: 10
            timeoutSeconds: 1
            failureThreshold: 3
          livenessProbe:
            httpGet:
              path: /healthz
              port: 18080
            initialDelaySeconds: 30
            periodSeconds: 20
            timeoutSeconds: 1
            failureThreshold: 3
          volumeMounts:
            - mountPath: /models
              name: volume-7iffj
      imagePullSecrets:
        - name: harbor-secret-user
      restartPolicy: Always
      volumes:
        - name: volume-7iffj
          hostPath:
            path: /mnt/data2/delivery/models/mineru
            type: Directory
```

说明：

1. 这套配置可以只在 Kuboard 编辑 YAML 时完成。
2. 如果改完后仍然解析不了公网域名，说明问题不在这个 Pod 的 YAML，而在节点或集群 DNS 层。

### 4.2 推荐稳定版 Deployment

适用场景：

- 你希望后面继续向多实例和规范化部署演进
- 你不想继续绑死在单节点和宿主机网络上

建议版本：

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: mineru
  namespace: delivery
spec:
  replicas: 1
  revisionHistoryLimit: 10
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1
      maxUnavailable: 0
  selector:
    matchLabels:
      k8s.kuboard.cn/name: mineru
  template:
    metadata:
      labels:
        k8s.kuboard.cn/name: mineru
    spec:
      dnsPolicy: ClusterFirst
      nodeSelector:
        accelerator: nvidia-gpu
      containers:
        - name: mineru
          image: harbor-operation.maas.com.cn/zskj/delivery/common/server/mineru-gpu-callback-service:v0.1.3
          imagePullPolicy: IfNotPresent
          env:
            - name: GPU_ID
              value: "0"
            - name: MINERU_DEVICE_MODE
              value: cuda
            - name: MINERU_DEVICE
              value: cuda
            - name: MINERU_MODEL_SOURCE
              value: local
            - name: MINERU_DEFAULT_LANG
              value: ch
            - name: PRELOAD_MODELS_ON_START
              value: "true"
          ports:
            - containerPort: 18080
              protocol: TCP
          resources:
            requests:
              cpu: "4"
              memory: 16Gi
            limits:
              cpu: "8"
              memory: 32Gi
              nvidia.com/gpu: "1"
          startupProbe:
            httpGet:
              path: /healthz
              port: 18080
            initialDelaySeconds: 60
            periodSeconds: 10
            timeoutSeconds: 1
            failureThreshold: 12
          readinessProbe:
            httpGet:
              path: /healthz
              port: 18080
            initialDelaySeconds: 5
            periodSeconds: 10
            timeoutSeconds: 1
            failureThreshold: 3
          livenessProbe:
            httpGet:
              path: /healthz
              port: 18080
            initialDelaySeconds: 30
            periodSeconds: 20
            timeoutSeconds: 1
            failureThreshold: 3
          volumeMounts:
            - mountPath: /models
              name: volume-7iffj
      imagePullSecrets:
        - name: harbor-secret-user
      volumes:
        - name: volume-7iffj
          hostPath:
            path: /mnt/data2/delivery/models/mineru
            type: Directory
```

你需要先给 GPU 节点打标签，例如：

```bash
kubectl label node worker-05 accelerator=nvidia-gpu
```

如果暂时没有统一的节点标签，也可以先继续单节点跑，但不要再写死 `nodeName`。

### 4.3 Service 和 Ingress 是否需要改

你当前的 Service 和 Ingress 基本可以保留。

原因：

1. Service 已经把 18080 正确代理到 Pod
2. Ingress 已经按域名把流量转发到 Service

只要 Deployment 端的 Pod 网络和 DNS 正常，Service/Ingress 通常不需要为了“出公网”做额外修改。

## 5. 在 Kuboard 里可以怎么操作

如果你只想通过可视化编辑修复，建议这样做：

1. 打开 Deployment 的 YAML 编辑页
2. 删除 `hostNetwork: true`
3. 删除 `dnsPolicy: ClusterFirstWithHostNet`
4. 临时改成 `dnsPolicy: None` 并添加 `dnsConfig`
5. 删除 `nodeName: worker-05`
6. 补 `readinessProbe` 和 `livenessProbe`
7. 保存并观察新 Pod 日志

改完后在容器内立刻验证：

```bash
cat /etc/resolv.conf
getent hosts fujian-public.oss-cn-beijing.aliyuncs.com
curl -I https://fujian-public.oss-cn-beijing.aliyuncs.com
curl http://127.0.0.1:18080/healthz
```

如果这时还是无法解析外部域名，说明：

- 节点本身就不通外网
- 或集群限制了 DNS / 出口流量

这种情况下必须继续查：

- CoreDNS
- NodeLocal DNS
- 节点路由/NAT
- 防火墙/安全组

## 6. 后续多实例应该怎么做

### 6.1 当前项目能直接做的多实例策略

可以先做：

1. 每个 Pod 申请 1 张 GPU
2. 每个 Pod 加载一套模型
3. 用 `replicas` 扩成多个 Pod
4. 用 Service/Ingress 做入口流量分发

这个策略适合：

- 只依赖异步回调结果
- 不强依赖 `GET /v1/jobs/{job_id}` 查状态

### 6.2 当前项目不建议直接做的自动伸缩

暂时不建议直接上 HPA，原因有 4 个：

1. 任务状态是进程内内存，不是共享存储，见 [service/app.py](service/app.py#L132)
2. 后台任务在当前 Pod 本地执行，没有独立队列，见 [service/app.py](service/app.py#L422)
3. 自动缩容时，Pod 可能在任务处理中被杀掉
4. GPU 推理型服务通常不适合只看 CPU 做扩缩容

### 6.3 真要做自动伸缩，需要先改哪些东西

建议按下面顺序演进：

1. 把 `_jobs` 从进程内字典迁到 Redis 或数据库
2. 把后台任务从 FastAPI `BackgroundTasks` 改成独立任务队列
3. 给任务增加“处理中不可被随意终止”的控制能力
4. 给 Pod 增加优雅退出和任务摘流逻辑
5. 再考虑 HPA 或 KEDA

更具体一点：

1. 状态存储：Redis / MySQL / PostgreSQL
2. 任务队列：Celery / RQ / Arq / Kafka 消费模型
3. 缩容保护：`preStop`、`terminationGracePeriodSeconds`、PDB
4. 扩缩容指标：队列堆积数、处理中任务数、平均耗时、失败率

### 6.4 你现在阶段最稳的策略

建议分两阶段：

第一阶段：

1. 先修公网和 DNS
2. 保持 `replicas: 1`
3. 验证 GPU、模型、OSS、回调都稳定

第二阶段：

1. 改成多副本手工扩容
2. 仍然主要依赖回调，不把 `/v1/jobs/{job_id}` 当成跨 Pod 一致查询接口
3. 等任务状态外置后，再上自动伸缩

## 7. 关于副本、Pod 和自动伸缩，你可以这样理解

为了方便记忆，可以用下面这组对应关系：

- Pod：一台正在跑的服务实例
- 副本数：这类实例一共跑几台
- Deployment：负责保证这些实例一直按目标数量运行
- Service：给这些实例提供一个稳定入口
- Ingress：把外部域名请求转发到 Service
- HPA：根据指标自动把副本数改大或改小

## 8. 当前最推荐的落地动作

如果你现在就要改，优先做下面 6 件事：

1. 删除 `hostNetwork: true`
2. 删除 `nodeName: worker-05`
3. 临时加 `dnsPolicy: None` 和公网 `dnsConfig.nameservers`
4. 保持 `replicas: 1`
5. 补齐 `readinessProbe` 和 `livenessProbe`
6. 等公网访问稳定后，再评估多副本

## 9. 判断“是不是只靠 YAML 就能修好”的标准

改完 Deployment 后，如果新 Pod 里执行下面命令恢复正常：

```bash
getent hosts fujian-public.oss-cn-beijing.aliyuncs.com
curl -I https://fujian-public.oss-cn-beijing.aliyuncs.com
```

那就说明：

- 这次问题主要是 Pod 的网络/DNS 配置导致的

如果还是失败，说明：

- 问题已经上升到节点或集群层
- 需要运维侧继续处理 CoreDNS、NodeLocal DNS、节点出网或安全策略

## 10. 和仓库现有文档的关系

如果你要继续查 GPU 相关问题，可同时参考：

- [K8S_GPU_DEBUG_GUIDE.md](K8S_GPU_DEBUG_GUIDE.md)
- [MULTI_INSTANCE_AND_DOCKERHUB_RUNBOOK.md](../deployment-docker/MULTI_INSTANCE_AND_DOCKERHUB_RUNBOOK.md)

本文聚焦的是：

- 公网访问
- DNS/Deployment YAML 修正
- 多实例与自动伸缩边界
