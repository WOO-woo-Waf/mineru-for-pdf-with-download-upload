# 昇腾服务器直接构建和运行

如果昇腾服务器可以访问构建所需的镜像源、PyPI 源、MinerU 官方 Dockerfile 地址，可以直接在昇腾服务器上构建并运行两个容器：

- `mineru-pdf-callback-service`：业务编排容器。
- `mineru-processor-ascend`：昇腾 PDF 处理容器。

## 构建和运行是否都需要昇腾卡

构建镜像不等于运行容器：

- 构建阶段：主要下载基础镜像、安装 Python 包、下载/准备 MinerU 模型。通常不需要 NPU 设备参与。
- 运行阶段：昇腾处理容器真正调用 MinerU 解析 PDF，需要昇腾驱动、CANN、`/dev/davinci*` 和 `/usr/local/Ascend/driver`。

如果直接在昇腾服务器构建和运行，架构天然匹配，不需要 buildx 跨架构。

## 当前 Dockerfile 分工

### 官方 Ascend Dockerfile

MinerU 官方提供的是 `docker/china/npu.Dockerfile`，用于构建基础处理镜像：

```bash
docker build --network=host -t mineru:npu-vllm-latest -f npu.Dockerfile .
```

这个镜像负责：

- 使用 Ascend/vLLM 基础环境。
- 安装 MinerU。
- 下载 MinerU 模型。
- 提供 `mineru` CLI、`mineru-api`、`mineru-openai-server` 等官方能力。

### 本仓库业务 Dockerfile

`docker/Dockerfile` 是业务编排容器：

- 不安装 MinerU。
- 不加载模型。
- 不占用昇腾卡。
- 只负责下载 PDF、调用处理器、生成 txt、压缩 zip、上传 OSS/MinIO、回调。

### 本仓库昇腾处理器 Dockerfile

`docker/processor-ascend/Dockerfile` 是 wrapper：

```dockerfile
ARG MINERU_ASCEND_BASE_IMAGE=mineru:npu-vllm-latest
FROM ${MINERU_ASCEND_BASE_IMAGE}
```

它基于官方 Ascend 镜像加一层很薄的 HTTP 适配服务：

- 对外提供 `GET /healthz`。
- 对内提供 `POST /v1/process`。
- 接收 `input_path` 和 `output_dir`。
- 调用官方镜像里的 `mineru` CLI。
- 把解析结果写回共享目录。

这就是为什么我们的 Dockerfile 和官方不同：官方镜像解决“PDF 解析能力”，我们的 wrapper 解决“业务容器如何稳定调用这个能力”。

## 模型在哪里

直接按官方 `npu.Dockerfile` 构建 `mineru:npu-vllm-latest` 时，模型由官方 Dockerfile 在构建阶段下载/准备到镜像内部，并设置 `MINERU_MODEL_SOURCE=local`。

运行时 `mineru-processor-ascend` 继承这个官方基础镜像，所以默认使用镜像内的本地模型。

当前 compose 里还有：

```yaml
${ASCEND_PROCESSOR_MODELS_DIR:-./models}:/models:ro
```

这是为后续改成外置模型目录预留的挂载。默认官方构建路径仍以官方镜像自身配置为准；如果要强制使用 `/models`，需要同步配置 MinerU 的模型配置文件或命令模板。

## 前置检查

```bash
uname -m
npu-smi info
ls /dev/davinci*
ls /usr/local/Ascend/driver
docker --version
docker compose version
```

如果只用 0 号卡，默认配置可以先不改：

```env
ASCEND_RT_VISIBLE_DEVICES=0
```

如果用其他卡，需要同步改：

- `.env` 的 `ASCEND_RT_VISIBLE_DEVICES`
- `compose.ascend-stack.yaml` 的 `/dev/davinci0`

## 构建

```bash
cp .env.example .env

# 编辑 OSS/MinIO、模型路径、卡号等配置
vim .env

bash scripts/ascend_stack_build_on_server.sh
```

这个脚本会：

1. 下载 MinerU 官方 Ascend `npu.Dockerfile` 到 `./temp/mineru-npu.Dockerfile`。
2. 构建 `mineru:npu-vllm-latest`。
3. 构建 `mineru-pdf-callback-service:v0.3.0`。
4. 构建 `mineru-pdf-processor-ascend:v0.3.0`。

如果你已经手动下载了官方 `npu.Dockerfile`：

```bash
NPU_DOCKERFILE_PATH=/path/to/npu.Dockerfile bash scripts/ascend_stack_build_on_server.sh
```

## 启动

```bash
bash scripts/ascend_stack_start.sh
```

等价于：

```bash
docker compose -f compose.ascend-stack.yaml up -d --no-build
```

检查：

```bash
curl http://127.0.0.1:18080/healthz
curl http://127.0.0.1:18082/healthz
docker logs --tail 200 mineru-pdf-callback-service-v0.3.0
docker logs --tail 200 mineru-pdf-processor-ascend-v0.3.0
```

## 联动链路

```text
业务方
  -> POST http://server:18080/v1/process
  -> 业务容器下载 PDF 到 /work/jobs/<job_id>/download
  -> 业务容器 POST http://mineru-processor-ascend:8000/v1/process
  -> 昇腾处理容器调用 mineru CLI
  -> 昇腾处理容器写 /work/jobs/<job_id>/parse
  -> 业务容器读取 parse 目录
  -> 生成 txt
  -> 压缩 zip
  -> 上传 OSS/MinIO
  -> 回调 callback_url
```

两个容器共享：

```yaml
${MINERU_JOB_WORK_DIR:-./temp/jobs}:/work/jobs
```

## 测试

先直测处理容器，不依赖 OSS：

```bash
python3 scripts/test_ascend_stack.py --local-pdf ./sample.pdf --skip-business
```

再测完整业务链路，需要 OSS/MinIO 可用：

```bash
python3 scripts/test_ascend_stack.py \
  --local-pdf ./sample.pdf \
  --pdf-url "https://example.com/sample.pdf" \
  --download-result
```

## 常见问题

1. 构建失败找不到 `mineru:npu-vllm-latest`

   说明官方 Ascend 基础镜像没有构建成功。先单独检查：

   ```bash
   docker images | grep mineru
   ```

2. `/healthz` 成功但解析失败

   `/healthz` 只说明 HTTP adapter 起来了。解析失败要看：

   ```bash
   docker logs --tail 300 mineru-pdf-processor-ascend-v0.3.0
   ```

3. 找不到模型

   默认模型在官方基础镜像内部。如果你改成外置 `/models`，需要确保 MinerU 配置也指向 `/models`，不能只挂载目录。
