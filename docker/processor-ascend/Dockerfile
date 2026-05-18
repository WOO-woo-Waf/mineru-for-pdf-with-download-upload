ARG MINERU_ASCEND_BASE_IMAGE=mineru:npu-vllm-latest
FROM ${MINERU_ASCEND_BASE_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
  PYTHONUNBUFFERED=1 \
  PIP_NO_CACHE_DIR=1 \
  TZ=Asia/Shanghai \
  MINERU_MODEL_SOURCE=local \
  MINERU_DEVICE_MODE=npu \
  MINERU_DEVICE=npu \
  MINERU_PROCESSOR_PARSE_BACKEND=pipeline \
  MINERU_PROCESSOR_TIMEOUT_SECONDS=3600

ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple
ENV PIP_INDEX_URL=${PIP_INDEX_URL}

WORKDIR /opt/processor

RUN set -eux; \
  python -m pip install --no-cache-dir -U pip setuptools wheel \
    -i "${PIP_INDEX_URL}" --trusted-host mirrors.aliyun.com; \
  python -m pip install --no-cache-dir fastapi "uvicorn[standard]" loguru pydantic \
    -i "${PIP_INDEX_URL}" --trusted-host mirrors.aliyun.com; \
  python -m pip cache purge || true

COPY docker/processor-service /opt/processor/processor_service

EXPOSE 8000

CMD ["uvicorn", "processor_service.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
