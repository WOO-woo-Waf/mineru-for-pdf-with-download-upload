ARG BASE_IMAGE=python:3.10-slim-bookworm
FROM ${BASE_IMAGE}

ENV DEBIAN_FRONTEND=noninteractive \
  PYTHONDONTWRITEBYTECODE=1 \
  PYTHONUNBUFFERED=1 \
  PIP_NO_CACHE_DIR=1 \
  TZ=Asia/Shanghai \
  MINERU_MODEL_SOURCE=local \
  MINERU_DEVICE_MODE=cuda \
  MINERU_DEVICE=cuda \
  MINERU_VRAM_GB=16 \
  MINERU_TOOLS_CONFIG_JSON=/root/mineru.json \
  JOB_WORK_ROOT=/work/jobs \
  MINERU_PARSE_BACKEND=hybrid-http-client \
  MINERU_OPENAI_SERVER_URL=http://mineru-openai-server:30000 \
  MINERU_VL_MODEL_NAME=OpenDataLab/MinerU2.5-Pro-2604-1.2B

ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple
ENV PIP_INDEX_URL=${PIP_INDEX_URL}

ARG MINERU_EXTRAS=core,vllm,pipeline
ARG MINERU_MODEL_TYPE=hybrid
ARG MINERU_PIP_SPEC=mineru[core,vllm,pipeline]@git+https://github.com/opendatalab/MinerU.git@mineru-3.1.0-released
ARG MINERU_MODEL_DOWNLOAD_SOURCE=modelscope
ARG ENABLE_CUDA_TORCH=1
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cu124
ARG DOWNLOAD_MODELS_AT_BUILD=0

# 换源 + 系统库 + 基础网络工具 + 时区，合并为单层减少镜像体积
RUN set -eux; \
    if [ -f /etc/apt/sources.list.d/debian.sources ]; then \
      sed -i 's|http://deb.debian.org/debian|https://mirrors.aliyun.com/debian|g' /etc/apt/sources.list.d/debian.sources; \
      sed -i 's|http://security.debian.org/debian-security|https://mirrors.aliyun.com/debian-security|g' /etc/apt/sources.list.d/debian.sources; \
    elif [ -f /etc/apt/sources.list ]; then \
      sed -i 's|http://deb.debian.org/debian|https://mirrors.aliyun.com/debian|g' /etc/apt/sources.list; \
      sed -i 's|http://security.debian.org/debian-security|https://mirrors.aliyun.com/debian-security|g' /etc/apt/sources.list; \
    fi; \
    apt-get update && \
    apt-get install -y --no-install-recommends \
      ca-certificates \
      curl \
      git \
      tzdata \
      iputils-ping \
      telnet \
      net-tools \
      dnsutils \
      procps \
      fonts-noto-core \
      fonts-noto-cjk \
      fontconfig \
      libgl1 \
      libglib2.0-0 \
      libsm6 \
      libxext6 \
      libxrender1 \
    && fc-cache -fv \
    && ln -snf /usr/share/zoneinfo/${TZ} /etc/localtime \
    && echo "${TZ}" > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/app

COPY docker/download_models.py /opt/app/docker/download_models.py
# ---------------------------------------------------------------
# Python 依赖安装 — 顺序关键，合并为单层避免冗余层累积
#
# 1. 先装 CUDA PyTorch（如启用），pip 后续解析 mineru 依赖时
#    检测到 torch 已满足要求，不会再拉取 CPU 版本，节省数 GB 空间。
# 2. --extra-index-url 保证 mineru 若需补充 torch 相关包时
#    也从 CUDA 索引拉取，不回退到 CPU wheel。
# 3. 最后删除 .pyc 字节码文件进一步减小镜像体积。
# ---------------------------------------------------------------
RUN set -eux; \
  python -m pip install -U pip setuptools wheel \
    -i "${PIP_INDEX_URL}" --trusted-host mirrors.aliyun.com; \
  if [ "${ENABLE_CUDA_TORCH}" = "1" ]; then \
    python -m pip install torch torchvision torchaudio \
      --index-url "${TORCH_INDEX_URL}"; \
  fi; \
  python -m pip install "${MINERU_PIP_SPEC}" \
    -i "${PIP_INDEX_URL}" \
    --extra-index-url "${TORCH_INDEX_URL}" \
    --trusted-host mirrors.aliyun.com; \
  python -m pip install "transformers==4.49.0" huggingface_hub modelscope fastapi "uvicorn[standard]" requests oss2 minio loguru \
    -i "${PIP_INDEX_URL}" \
    --trusted-host mirrors.aliyun.com; \
  find /usr/local/lib/python3.10 -name "*.pyc" -delete 2>/dev/null || true; \
  find /usr/local/lib/python3.10 -type d -name "__pycache__" -empty -delete 2>/dev/null || true

RUN mkdir -p /models /models/pipeline /models/vlm

RUN set -eux; \
  if [ "${DOWNLOAD_MODELS_AT_BUILD}" = "1" ]; then \
    export MINERU_MODEL_SOURCE="${MINERU_MODEL_DOWNLOAD_SOURCE}"; \
    python /opt/app/docker/download_models.py \
      --models-root /models \
      --source "${MINERU_MODEL_DOWNLOAD_SOURCE}" \
      --vl-model-name "${MINERU_VL_MODEL_NAME}"; \
    export MINERU_MODEL_SOURCE=local; \
  else \
    echo "Skip model download at build time; expect host mount at /models"; \
  fi

RUN mkdir -p /work/jobs /outputs /downloads

COPY docker/mineru.json /root/mineru.json
COPY service /opt/app/service

EXPOSE 18080

CMD ["uvicorn", "service.app:app", "--host", "0.0.0.0", "--port", "18080", "--workers", "1"]
