# Docker 容器运行配置说明

本文档专门说明这个项目在 Docker 容器运行时会用到哪些配置、哪些环境变量是必填的、哪些是选填的，以及不同场景下应该怎么改。

适用范围：

- 单实例启动：bash scripts/docker_start.sh
- 自动多卡启动：bash scripts/docker_start_auto_gpu.sh
- Docker Compose 直接启动：docker compose -f compose.yaml up -d

## 1. 运行时配置入口

当前项目的运行时配置统一来自以下两个位置：

1. .env
2. compose.yaml

其中：

- .env 是你平时要修改的地方
- compose.yaml 负责把这些环境变量注入到容器中

结论：

- 日常部署时，主要改 .env
- 一般不需要改 compose.yaml，除非你要调整容器结构本身

## 2. 配置分组总览

当前 .env 可以分成 8 组：

1. 镜像与发布配置
2. 运行配置
3. GPU 与模型行为
4. 构建参数
5. 存储配置
6. 回调与下载超时
7. 宿主机资源限制
8. 自动 GPU 分配脚本参数

下面逐组说明。

## 3. 镜像与发布配置

这一组控制镜像名、版本号、容器名，以及 Docker Hub / Harbor 推送行为。

### 3.1 关键变量

- MINERU_IMAGE_NAME
  - 作用：本地镜像名
  - 默认示例：mineru-gpu-callback-service

- MINERU_CONTAINER_BASENAME
  - 作用：容器名前缀
  - 默认示例：mineru-gpu-callback-service

- MINERU_VERSION
  - 作用：版本号，也是镜像 tag 的主来源
  - 默认示例：v0.1.3

- DOCKERHUB_NAMESPACE
  - 作用：Docker Hub 命名空间
  - 例子：your-org 或 your-user

- DOCKERHUB_REPO
  - 作用：Docker Hub 仓库名
  - 留空时默认跟随 MINERU_IMAGE_NAME

- DOCKERHUB_TAG
  - 作用：Docker Hub 推送 tag
  - 留空时默认跟随 MINERU_VERSION

- HARBOR_URL
  - 作用：Harbor 地址

- HARBOR_PROJECT
  - 作用：Harbor 项目路径

- DOCKER_HARBOR_USR
  - 作用：Harbor 登录用户名

- DOCKER_HARBOR_PSW
  - 作用：Harbor 登录密码
   
### 3.2 推荐改法

如果只是正常发版，优先只改：

- MINERU_VERSION

因为当前脚本已经做了联动：

- compose 启动镜像会自动使用 MINERU_IMAGE_NAME:MINERU_VERSION
- 容器名会自动变成 MINERU_CONTAINER_BASENAME-MINERU_VERSION
- Docker Hub tag 留空时自动跟随 MINERU_VERSION
- Harbor 推送默认复用本地镜像全名

### 3.3 什么时候需要改 MINERU_IMAGE_NAME

只有以下情况才需要改：

- 你要换整个项目镜像名
- 你要并行维护另一套不同服务名的镜像

一般发版不改这个值。

## 4. 运行配置

这一组决定容器启动后服务怎么对外暴露，以及模型目录和任务目录挂载到哪里。

### 4.1 关键变量

- MINERU_HOST_MODELS_DIR
  - 作用：宿主机模型目录
  - 会挂载到容器内的 /models
  - 推荐：使用宿主机模型挂载，避免模型打进镜像

- MINERU_JOB_WORK_DIR
  - 作用：宿主机任务工作目录
  - 会挂载到容器内的 /work/jobs
  - 用于保存下载文件、解析过程和输出结果

- SERVICE_PORT
  - 作用：服务映射到宿主机的端口
  - 例如 18080、11451

- DOWNLOAD_MODELS_AT_BUILD
  - 作用：构建镜像时是否下载模型
  - 0：不下载，推荐
  - 1：构建时下载，不推荐常规部署使用

### 4.2 推荐配置

推荐使用：

- 宿主机提前准备模型
- MINERU_HOST_MODELS_DIR 指向宿主机模型目录
- DOWNLOAD_MODELS_AT_BUILD=0

这样可以显著减少镜像体积，也避免每次 build 都重新下载模型。

## 5. GPU 与模型行为

这一组决定容器内 MinerU 使用哪张卡、预估多少显存、是否预热模型。

### 5.1 关键变量

- GPU_ID
  - 作用：指定容器使用哪张 GPU
  - 例子：0、1、2

- MINERU_VRAM_GB
  - 作用：MinerU 的显存预算
  - 不是驱动层硬限制，而是应用层参数

- MINERU_MIN_BATCH_INFERENCE_SIZE
  - 作用：页级分批推理批大小
  - 越大通常吞吐越高，但显存占用也更高

- MINERU_DEFAULT_LANG
  - 作用：默认 OCR 语言
  - 默认示例：ch

- MINERU_FORMULA_ENABLE
  - 作用：是否启用公式解析

- MINERU_TABLE_ENABLE
  - 作用：是否启用表格解析

- PRELOAD_MODELS_ON_START
  - 作用：容器启动时是否预加载模型
  - true：首单更快
  - false：启动更快，但首单更慢

### 5.2 建议

如果你的 GPU 显存比较紧：

1. 先降低 MINERU_VRAM_GB
2. 再降低 MINERU_MIN_BATCH_INFERENCE_SIZE

如果你的服务更强调首单时延：

- 保持 PRELOAD_MODELS_ON_START=true

## 6. 构建参数

这一组主要影响 docker build 阶段，不直接影响接口协议，但会影响构建成功率、速度和镜像来源。

### 6.1 关键变量

- BASE_IMAGE
  - 作用：Python 基础镜像

- PIP_INDEX_URL
  - 作用：pip 源
  - 国内环境推荐阿里云镜像源

- MINERU_EXTRAS
  - 作用：安装 mineru 时附加 extras

- MINERU_MODEL_TYPE
  - 作用：模型类型
  - 当前默认 pipeline

- ENABLE_CUDA_TORCH
  - 作用：是否安装 CUDA 版 torch
  - 1：安装
  - 0：不安装

- TORCH_INDEX_URL
  - 作用：CUDA PyTorch 的索引地址

### 6.2 说明

大多数运行时问题不需要改这组变量。

这组通常只在以下场景调整：

- build 失败需要切换基础镜像
- 内网环境需要换 pip 源
- 想切换 CUDA 版 torch 安装策略

## 7. 存储配置

这一组决定容器把结果文件上传到哪里。

### 7.1 存储切换开关

- STORAGE_TYPE
  - aliyun-oss：上传到阿里云 OSS
  - minio-s3：上传到 MinIO

- STORAGE_TENANT_ID
  - 作用：对象路径中的租户目录

- STORAGE_USER_ID
  - 作用：对象路径中的用户目录

### 7.2 阿里云 OSS 变量

当 STORAGE_TYPE=aliyun-oss 时，主要使用：

- ALIYUN_OSS_ENDPOINT
- ALIYUN_OSS_INTERNAL_ENDPOINT
- ALIYUN_OSS_BUCKET_NAME
- ALIYUN_OSS_ACCESS_KEY_ID
- ALIYUN_OSS_ACCESS_KEY_SECRET
- ALIYUN_OSS_REGION
- ALIYUN_OSS_TENANT_PATH_PREFIX
- ALIYUN_OSS_SIGNED_URL_EXPIRE

说明：

- INTERNAL_ENDPOINT 适合内网上传
- ENDPOINT 用于生成对外可访问的签名下载地址
- 如果只配内网域名，回调给业务侧的下载链接会不可访问

### 7.3 MinIO 变量

当 STORAGE_TYPE=minio-s3 时，主要使用：

- MINIO_ENDPOINT
- MINIO_ACCESS_KEY
- MINIO_SECRET_KEY
- MINIO_BUCKET_NAME
- MINIO_REGION
- MINIO_TENANT_PATH_PREFIX
- MINIO_SECURE
- MINIO_PRESIGNED_URL_EXPIRATION

说明：

- MINIO_SECURE=false 适用于 http
- MINIO_SECURE=true 适用于 https
- MINIO_ENDPOINT 可以写完整地址，例如 http://127.0.0.1:9000

### 7.4 结论

镜像只需要打一次。

如果只是从 OSS 切到 MinIO，或者从 MinIO 切回 OSS：

1. 修改 .env 里的 STORAGE_TYPE
2. 修改对应存储参数
3. 重启容器

不需要重新构建镜像。

## 8. 回调与下载超时

这一组决定下载 PDF 和回调业务方时的超时及重试策略。

### 8.1 关键变量

- CALLBACK_TIMEOUT_SECONDS
  - 作用：每次回调请求超时时间

- CALLBACK_RETRIES
  - 作用：回调失败后的重试次数

- DOWNLOAD_TIMEOUT_SECONDS
  - 作用：下载源 PDF 的超时时间

### 8.2 建议

如果你的源 PDF 地址较慢：

- 提高 DOWNLOAD_TIMEOUT_SECONDS

如果你的业务回调服务偶尔抖动：

- 适当提高 CALLBACK_RETRIES
- 必要时提高 CALLBACK_TIMEOUT_SECONDS

## 9. 宿主机资源限制

这一组决定 Compose 启动时对 CPU、内存和共享内存的限制。

### 9.1 关键变量

- HOST_CPUS_LIMIT
  - 作用：容器 CPU 限额

- HOST_MEM_LIMIT
  - 作用：容器内存上限

- SHM_SIZE
  - 作用：共享内存大小

### 9.2 建议

如果 PDF 很大或者页面较多，且出现中间处理异常，可以优先检查：

- HOST_MEM_LIMIT 是否过低
- SHM_SIZE 是否过小

## 10. 自动 GPU 分配脚本参数

这一组只给 scripts/docker_start_auto_gpu.sh 使用。

### 10.1 关键变量

- INSTANCE_COUNT
  - 作用：希望启动多少个实例

- MIN_FREE_MEM_MB
  - 作用：判定 GPU 空闲时要求的最小空闲显存

- MAX_GPU_UTIL
  - 作用：判定 GPU 空闲时允许的最大 GPU 利用率

- PROJECT_PREFIX
  - 作用：Compose project 前缀

### 10.2 说明

这个脚本会根据 nvidia-smi 结果自动筛选空闲 GPU，然后按 GPU 分别起多个实例。

如果你不是多卡自动分配场景，可以完全不关心这一组变量。

## 11. 最小必填集合

如果你只是做单实例常规部署，至少需要确认这些变量是对的：

1. MINERU_VERSION
2. MINERU_HOST_MODELS_DIR
3. MINERU_JOB_WORK_DIR
4. SERVICE_PORT
5. GPU_ID
6. STORAGE_TYPE
7. 当前存储类型对应的一组连接参数

如果你要推镜像，还要额外确认：

1. Docker Hub：DOCKERHUB_NAMESPACE
2. Harbor：HARBOR_URL、HARBOR_PROJECT、DOCKER_HARBOR_USR、DOCKER_HARBOR_PSW

## 12. 常见场景示例

### 12.1 单机单卡，阿里云 OSS

建议重点检查：

- GPU_ID=0
- STORAGE_TYPE=aliyun-oss
- ALIYUN_OSS_BUCKET_NAME=fujian-public
- SERVICE_PORT=18080

### 12.2 单机单卡，MinIO

建议重点检查：

- GPU_ID=0
- STORAGE_TYPE=minio-s3
- MINIO_ENDPOINT=http://your-minio:9000
- MINIO_BUCKET_NAME=fujian-public

### 12.3 多卡自动分配

建议重点检查：

- INSTANCE_COUNT
- MIN_FREE_MEM_MB
- MAX_GPU_UTIL
- PROJECT_PREFIX

启动方式：

- bash scripts/docker_start_auto_gpu.sh

## 13. 推荐操作顺序

### 13.1 第一次部署

1. 复制 .env.example 为 .env
2. 修改 MINERU_VERSION
3. 配置模型目录、端口、GPU、存储参数
4. 执行 bash scripts/docker_build.sh
5. 执行 bash scripts/docker_start.sh

### 13.2 后续发版

1. 修改 MINERU_VERSION
2. 重新构建镜像
3. 重启容器

### 13.3 只切换存储

1. 修改 STORAGE_TYPE
2. 修改对应存储参数
3. 重启容器

不需要重新 build。

## 14. 排错建议

### 14.1 容器启动了但上传失败

优先检查：

- STORAGE_TYPE 是否正确
- 当前存储类型的 bucket、endpoint、ak/sk 是否正确
- 目标存储服务是否从容器网络可达

### 14.2 回调失败

优先检查：

- CALLBACK_TIMEOUT_SECONDS
- CALLBACK_RETRIES
- callback_url 是否可达

### 14.3 GPU 没用上

优先检查：

- 主机 nvidia-smi 是否正常
- Docker 是否具备 GPU 运行能力
- GPU_ID 是否正确

### 14.4 模型加载失败

优先检查：

- MINERU_HOST_MODELS_DIR 是否挂载正确
- /models 目录内文件是否完整
- DOWNLOAD_MODELS_AT_BUILD 是否与你的部署方式一致
