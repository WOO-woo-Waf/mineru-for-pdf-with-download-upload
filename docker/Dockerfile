ARG BASE_IMAGE=python:3.10-slim-bookworm
FROM ${BASE_IMAGE}

ENV DEBIAN_FRONTEND=noninteractive \
  PYTHONDONTWRITEBYTECODE=1 \
  PYTHONUNBUFFERED=1 \
  PIP_NO_CACHE_DIR=1 \
  TZ=Asia/Shanghai \
  JOB_WORK_ROOT=/work/jobs \
  PDF_PROCESSOR_BACKEND=external-http

ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple
ENV PIP_INDEX_URL=${PIP_INDEX_URL}

RUN set -eux; \
    if [ -f /etc/apt/sources.list.d/debian.sources ]; then \
      sed -i 's|http://deb.debian.org/debian|https://mirrors.aliyun.com/debian|g' /etc/apt/sources.list.d/debian.sources; \
      sed -i 's|http://security.debian.org/debian-security|https://mirrors.aliyun.com/debian-security|g' /etc/apt/sources.list.d/debian.sources; \
    elif [ -f /etc/apt/sources.list ]; then \
      sed -i 's|http://deb.debian.org/debian|https://mirrors.aliyun.com/debian|g' /etc/apt/sources.list; \
      sed -i 's|http://security.debian.org/debian-security|https://mirrors.aliyun.com/debian-security|g' /etc/apt/sources.list; \
    fi; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates tzdata; \
    ln -snf /usr/share/zoneinfo/${TZ} /etc/localtime; \
    echo "${TZ}" > /etc/timezone; \
    rm -rf /var/lib/apt/lists/*

WORKDIR /opt/app

RUN set -eux; \
  python -m pip install --no-cache-dir -U pip setuptools wheel \
    -i "${PIP_INDEX_URL}" --trusted-host mirrors.aliyun.com; \
  python -m pip install --no-cache-dir fastapi "uvicorn[standard]" loguru requests oss2 minio \
    -i "${PIP_INDEX_URL}" --trusted-host mirrors.aliyun.com; \
  python -m pip cache purge || true; \
  rm -rf /root/.cache/pip /tmp/pip-*; \
  find /usr/local/lib/python3.10 -name "*.pyc" -delete 2>/dev/null || true; \
  find /usr/local/lib/python3.10 -type d -name "__pycache__" -empty -delete 2>/dev/null || true

RUN mkdir -p /work/jobs

COPY service /opt/app/service

EXPOSE 18080

CMD ["uvicorn", "service.app:app", "--host", "0.0.0.0", "--port", "18080", "--workers", "1"]
