#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
import zipfile
from datetime import timedelta
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import oss2
import requests
from fastapi import BackgroundTasks, FastAPI, HTTPException
from loguru import logger
from pydantic import BaseModel, Field


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProcessRequest(BaseModel):
    file_url: str = Field(..., description="输入 PDF 的 URL")
    callback_url: str = Field(..., description="处理完成回调 URL")
    request_id: str | None = Field(default=None, description="业务请求 ID")
    method: str = Field(default="auto", description="MinerU parse method: auto/txt/ocr")
    lang: str | None = Field(default=None, description="OCR 语言，默认 ch")
    dump_middle_json: bool = Field(default=True, description="Whether to export middle json artifacts")
    dump_model_output: bool = Field(default=True, description="Whether to export model output artifacts")
    dump_orig_pdf: bool = Field(default=True, description="Whether to export original PDF artifact")
    dump_content_list: bool = Field(default=True, description="Whether to export content list artifacts")


class JobStatus(BaseModel):
    job_id: str
    status: str
    created_at: str
    updated_at: str
    file_url: str
    callback_url: str
    request_id: str | None = None
    error: str | None = None
    result: dict[str, Any] | None = None


class OSSUploader:
    def __init__(self) -> None:
        public_endpoint = _get_env("ALIYUN_OSS_ENDPOINT", "OSS_ENDPOINT").strip()
        upload_endpoint = _get_env("ALIYUN_OSS_INTERNAL_ENDPOINT", "ALIYUN_OSS_ENDPOINT", "OSS_ENDPOINT").strip()
        bucket_name = _get_env("ALIYUN_OSS_BUCKET_NAME", "OSS_BUCKET").strip()
        access_key_id = _get_env("ALIYUN_OSS_ACCESS_KEY_ID", "OSS_ACCESS_KEY_ID").strip()
        access_key_secret = _get_env("ALIYUN_OSS_ACCESS_KEY_SECRET", "OSS_ACCESS_KEY_SECRET").strip()
        endpoint = upload_endpoint or public_endpoint
        if not all([public_endpoint, endpoint, bucket_name, access_key_id, access_key_secret]):
            raise RuntimeError("OSS 配置不完整：请设置 ALIYUN_OSS_ENDPOINT/ALIYUN_OSS_BUCKET_NAME/ALIYUN_OSS_ACCESS_KEY_ID/ALIYUN_OSS_ACCESS_KEY_SECRET")

        auth = oss2.Auth(access_key_id, access_key_secret)
        self.upload_bucket = oss2.Bucket(auth, endpoint, bucket_name)
        self.sign_bucket = oss2.Bucket(auth, public_endpoint, bucket_name)
        self.storage_type = "aliyun-oss"
        self.bucket_name = bucket_name
        self.sign_expire = int(_get_env("ALIYUN_OSS_SIGNED_URL_EXPIRE", "OSS_SIGNED_URL_EXPIRE", default="86400"))

    def upload_file(self, local_path: Path, object_key: str) -> dict[str, str]:
        object_key = object_key.lstrip("/")
        self.upload_bucket.put_object_from_file(object_key, str(local_path))
        signed_url = self.sign_bucket.sign_url("GET", object_key, self.sign_expire)
        return {
            "object_key": object_key,
            "storage_type": self.storage_type,
            "storage_uri": f"oss://{self.bucket_name}/{object_key}",
            "url": signed_url,
        }


class MinIOUploader:
    def __init__(self) -> None:
        from minio import Minio

        endpoint = _get_env("MINIO_ENDPOINT").strip()
        bucket_name = _get_env("MINIO_BUCKET_NAME").strip()
        access_key = _get_env("MINIO_ACCESS_KEY").strip()
        secret_key = _get_env("MINIO_SECRET_KEY").strip()
        if not all([endpoint, bucket_name, access_key, secret_key]):
            raise RuntimeError("MinIO 配置不完整：请设置 MINIO_ENDPOINT/MINIO_BUCKET_NAME/MINIO_ACCESS_KEY/MINIO_SECRET_KEY")

        parsed = urlsplit(endpoint if "://" in endpoint else f"http://{endpoint}")
        secure = _str_to_bool(os.getenv("MINIO_SECURE"), parsed.scheme == "https")
        client_endpoint = parsed.netloc or parsed.path
        self.client = Minio(
            client_endpoint,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
            region=os.getenv("MINIO_REGION", "us-east-1").strip() or "us-east-1",
        )
        self.storage_type = "minio-s3"
        self.bucket_name = bucket_name
        self.sign_expire = int(os.getenv("MINIO_PRESIGNED_URL_EXPIRATION", "3600"))

    def upload_file(self, local_path: Path, object_key: str) -> dict[str, str]:
        object_key = object_key.lstrip("/")
        self.client.fput_object(self.bucket_name, object_key, str(local_path))
        signed_url = self.client.presigned_get_object(
            self.bucket_name,
            object_key,
            expires=timedelta(seconds=self.sign_expire),
        )
        return {
            "object_key": object_key,
            "storage_type": self.storage_type,
            "storage_uri": f"s3://{self.bucket_name}/{object_key}",
            "url": signed_url,
        }


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._chunks: list[str] = []

    def handle_data(self, data: str) -> None:
        if data:
            self._chunks.append(data)

    def get_text(self) -> str:
        return "".join(self._chunks)


_FENCED_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?```", re.MULTILINE)
_INLINE_CODE_RE = re.compile(r"`([^`]*)`")
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_BLOCKQUOTE_RE = re.compile(r"^\s*>\s?", re.MULTILINE)
_UL_RE = re.compile(r"^\s*[-+*•]\s+", re.MULTILINE)
_OL_RE = re.compile(r"^\s*\d+\.\s+", re.MULTILINE)


def _get_env(*names: str, default: str = "") -> str:
    for name in names:
        value = os.getenv(name)
        if value is not None and value != "":
            return value
    return default


def _str_to_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _strip_html_tags(text: str) -> str:
    parser = _HTMLTextExtractor()
    parser.feed(text)
    parser.close()
    return parser.get_text()


def markdown_to_text(markdown: str) -> str:
    text = markdown.replace("\r\n", "\n").replace("\r", "\n")
    text = _FENCED_CODE_BLOCK_RE.sub("\n", text)
    text = _INLINE_CODE_RE.sub(r"\1", text)
    text = _IMAGE_RE.sub(r"\1", text)
    text = _LINK_RE.sub(r"\1", text)
    text = _HEADING_RE.sub("", text)
    text = _BLOCKQUOTE_RE.sub("", text)
    text = _UL_RE.sub("", text)
    text = _OL_RE.sub("", text)
    text = (
        text.replace("**", "")
        .replace("__", "")
        .replace("*", "")
        .replace("_", "")
        .replace("~~", "")
    )
    text = _strip_html_tags(text)
    text = html.unescape(text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return text.strip() + "\n"


app = FastAPI(title="MinerU GPU Callback Service", version="0.2.0")

_jobs: dict[str, JobStatus] = {}
_jobs_lock = threading.Lock()
_parse_lock = threading.Lock()


def _save_job(job: JobStatus) -> None:
    with _jobs_lock:
        _jobs[job.job_id] = job


def _update_job(job_id: str, **kwargs: Any) -> JobStatus:
    with _jobs_lock:
        if job_id not in _jobs:
            raise KeyError(job_id)
        payload = _jobs[job_id].model_dump()
        payload.update(kwargs)
        payload["updated_at"] = now_iso()
        new_job = JobStatus(**payload)
        _jobs[job_id] = new_job
        return new_job


def _callback(url: str, payload: dict[str, Any]) -> None:
    retries = int(os.getenv("CALLBACK_RETRIES", "3"))
    timeout = int(os.getenv("CALLBACK_TIMEOUT_SECONDS", "10"))
    last_error = ""
    logger.info(
        "callback begin: url={}, retries={}, timeout={}, job_id={}, status={}",
        url,
        retries,
        timeout,
        payload.get("job_id"),
        payload.get("status"),
    )
    for attempt in range(1, retries + 1):
        try:
            logger.info("callback attempt {}/{} -> {}", attempt, retries, url)
            resp = requests.post(url, json=payload, timeout=timeout)
            if 200 <= resp.status_code < 300:
                logger.info("callback success: status_code={}, url={}", resp.status_code, url)
                return
            last_error = f"HTTP {resp.status_code}: {resp.text[:300]}"
            logger.warning("callback non-2xx: attempt={}/{}, {}", attempt, retries, last_error)
        except Exception as exc:
            last_error = str(exc)
            logger.warning("callback exception: attempt={}/{}, error={}", attempt, retries, last_error)
    logger.error("callback failed after retries: url={}, error={}", url, last_error)
    raise RuntimeError(f"回调失败: {last_error}")


def _download_pdf(url: str, path: Path) -> None:
    timeout = int(os.getenv("DOWNLOAD_TIMEOUT_SECONDS", "180"))
    logger.info("download begin: url={}, timeout={}s, target={}", url, timeout, path)
    resp = requests.get(url, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"下载失败: HTTP {resp.status_code}")
    path.write_bytes(resp.content)
    if path.stat().st_size == 0:
        raise RuntimeError("下载失败: 文件为空")
    logger.info("download success: target={}, size={} bytes", path, path.stat().st_size)


def _filename_from_url(file_url: str, default_name: str = "input.pdf") -> str:
    parsed = urlsplit(file_url)
    candidate = unquote(Path(parsed.path).name).strip()
    if not candidate:
        return default_name
    return candidate


def _ensure_runtime_env() -> None:
    if os.getenv("STORAGE_TYPE") is None:
        os.environ["STORAGE_TYPE"] = "aliyun-oss"
    if _processor_backend() == "local-mineru":
        gpu_id = os.getenv("GPU_ID", "").strip()
        configured_mode = (os.getenv("MINERU_DEVICE_MODE") or "").strip()
        configured_device = (os.getenv("MINERU_DEVICE") or "").strip()
        backend = _parse_backend()

        if gpu_id and backend == "pipeline":
            target = f"cuda:{gpu_id}"
            if configured_mode in {"", "cuda"}:
                os.environ["MINERU_DEVICE_MODE"] = target
                configured_mode = target
            if configured_device in {"", "cuda"}:
                os.environ["MINERU_DEVICE"] = target

        if not configured_mode:
            preferred = (os.getenv("MINERU_DEVICE") or ("cpu" if backend.endswith("http-client") else "cuda")).strip()
            os.environ["MINERU_DEVICE_MODE"] = preferred if preferred else "cpu"

        if os.getenv("MINERU_VIRTUAL_VRAM_SIZE") is None:
            configured = os.getenv("MINERU_VRAM_GB", "").strip()
            if configured.isdigit():
                os.environ["MINERU_VIRTUAL_VRAM_SIZE"] = configured
            else:
                current_device = os.environ["MINERU_DEVICE_MODE"]
                os.environ["MINERU_VIRTUAL_VRAM_SIZE"] = "16" if current_device.startswith(("cuda", "npu")) else "1"

        if os.getenv("MINERU_MODEL_SOURCE") is None:
            os.environ["MINERU_MODEL_SOURCE"] = "local"


def _processor_backend() -> str:
    return (os.getenv("PDF_PROCESSOR_BACKEND", "external-http").strip() or "external-http").lower()


def _parse_backend() -> str:
    return (os.getenv("MINERU_PARSE_BACKEND", "hybrid-http-client").strip() or "hybrid-http-client").lower()


def _backend_uses_openai_server(backend: str) -> bool:
    return backend.endswith("http-client")


def _openai_server_url() -> str:
    return os.getenv("MINERU_OPENAI_SERVER_URL", "http://mineru-openai-server:30000").strip() or "http://mineru-openai-server:30000"


def _probe_openai_server(timeout: int = 5) -> tuple[bool, str]:
    base_url = _openai_server_url().rstrip("/")
    errors: list[str] = []
    for path in ("/v1/models", "/health", ""):
        url = f"{base_url}{path}"
        try:
            resp = requests.get(url, timeout=timeout)
            if 200 <= resp.status_code < 300:
                return True, url
            errors.append(f"{url} -> HTTP {resp.status_code}")
        except Exception as exc:
            errors.append(f"{url} -> {exc}")
    return False, "; ".join(errors)


def _probe_external_processor(timeout: int = 5) -> tuple[bool, str]:
    health_url = os.getenv("PDF_PROCESSOR_HEALTH_URL", "").strip()
    if not health_url:
        return True, "PDF_PROCESSOR_HEALTH_URL not configured"
    try:
        resp = requests.get(health_url, timeout=timeout)
        if 200 <= resp.status_code < 300:
            return True, health_url
        return False, f"{health_url} -> HTTP {resp.status_code}"
    except Exception as exc:
        return False, f"{health_url} -> {exc}"


def _wait_for_openai_server() -> None:
    if not _backend_uses_openai_server(_parse_backend()):
        return
    if not _str_to_bool(os.getenv("PRELOAD_MODELS_ON_START", "true"), True):
        return

    timeout = int(os.getenv("MINERU_LOCAL_API_STARTUP_TIMEOUT_SECONDS", "300"))
    deadline = time.time() + timeout
    while time.time() < deadline:
        ok, detail = _probe_openai_server(timeout=5)
        if ok:
            logger.info("openai server ready: {}", detail)
            return
        logger.info("waiting openai server: {}", detail)
        time.sleep(5)
    raise RuntimeError(f"等待本地 MinerU OpenAI 服务超时: {_openai_server_url()}")
def _build_parse_dump_flags(req: ProcessRequest) -> dict[str, bool]:
    return {
        "f_dump_md": True,
        "f_dump_middle_json": req.dump_middle_json,
        "f_dump_model_output": req.dump_model_output,
        "f_dump_orig_pdf": req.dump_orig_pdf,
        "f_dump_content_list": req.dump_content_list,
    }


def _preload_models() -> None:
    if _processor_backend() != "local-mineru":
        logger.info("skip model preload for processor_backend={}", _processor_backend())
        return
    if not _str_to_bool(os.getenv("PRELOAD_MODELS_ON_START", "true"), True):
        return
    backend = _parse_backend()
    if _backend_uses_openai_server(backend):
        _wait_for_openai_server()
        return
    logger.info("skip explicit preload for backend={}; MinerU CLI will initialize lazily", backend)


def _build_parse_env(lang: str) -> dict[str, str]:
    env = os.environ.copy()
    env["MINERU_MODEL_SOURCE"] = env.get("MINERU_MODEL_SOURCE", "local")
    env["MINERU_FORMULA_ENABLE"] = "true" if _str_to_bool(os.getenv("MINERU_FORMULA_ENABLE", "true"), True) else "false"
    env["MINERU_TABLE_ENABLE"] = "true" if _str_to_bool(os.getenv("MINERU_TABLE_ENABLE", "true"), True) else "false"
    env["MINERU_DEFAULT_LANG"] = lang
    if os.getenv("MINERU_VL_MODEL_NAME"):
        env["MINERU_VL_MODEL_NAME"] = os.getenv("MINERU_VL_MODEL_NAME", "")
    if os.getenv("MINERU_VL_API_KEY"):
        env["MINERU_VL_API_KEY"] = os.getenv("MINERU_VL_API_KEY", "")
    if os.getenv("MINERU_HYBRID_BATCH_RATIO"):
        env["MINERU_HYBRID_BATCH_RATIO"] = os.getenv("MINERU_HYBRID_BATCH_RATIO", "")
    if os.getenv("MINERU_HYBRID_FORCE_PIPELINE_ENABLE"):
        env["MINERU_HYBRID_FORCE_PIPELINE_ENABLE"] = os.getenv("MINERU_HYBRID_FORCE_PIPELINE_ENABLE", "")
    return env


def _processor_dump_flags(req: ProcessRequest) -> dict[str, bool]:
    return {
        "dump_md": True,
        "dump_middle_json": req.dump_middle_json,
        "dump_model_output": req.dump_model_output,
        "dump_orig_pdf": req.dump_orig_pdf,
        "dump_content_list": req.dump_content_list,
    }


def _find_markdown_artifact(parse_root: Path) -> Path:
    md_files = [p for p in parse_root.rglob("*") if p.is_file() and p.suffix.lower() in {".md", ".markdown"}]
    if not md_files:
        raise RuntimeError("解析完成但未找到 md 文件")
    selected = max(md_files, key=lambda p: p.stat().st_size)
    logger.info("parse success: md_file={}, size={} bytes", selected, selected.stat().st_size)
    return selected


def _safe_extract_zip(zip_path: Path, target_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    target_root = target_dir.resolve()
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.infolist():
            destination = (target_root / member.filename).resolve()
            try:
                destination.relative_to(target_root)
            except ValueError:
                raise RuntimeError(f"处理器返回 ZIP 包含非法路径: {member.filename}")
        archive.extractall(target_root)


def _copy_tree_contents(source_dir: Path, target_dir: Path) -> None:
    source_dir = source_dir.resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    if not source_dir.exists() or not source_dir.is_dir():
        raise RuntimeError(f"处理器结果目录不存在: {source_dir}")
    for child in source_dir.iterdir():
        destination = target_dir / child.name
        if child.is_dir():
            if destination.exists():
                shutil.rmtree(destination)
            shutil.copytree(child, destination)
        else:
            shutil.copy2(child, destination)


def _download_processor_zip(url: str, parse_root: Path) -> None:
    timeout = int(os.getenv("PDF_PROCESSOR_FETCH_TIMEOUT_SECONDS", "600"))
    zip_path = parse_root.parent / "processor-result.zip"
    logger.info("processor result download begin: url={}, target={}", url, zip_path)
    resp = requests.get(url, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"处理器结果下载失败: HTTP {resp.status_code}, body={resp.text[:300]}")
    zip_path.write_bytes(resp.content)
    _safe_extract_zip(zip_path, parse_root)
    logger.info("processor result zip extracted: zip_path={}, output_dir={}", zip_path, parse_root)


def _write_processor_files(files: dict[str, Any], parse_root: Path) -> None:
    for relative_path, content in files.items():
        destination = (parse_root / relative_path).resolve()
        try:
            destination.relative_to(parse_root.resolve())
        except ValueError:
            raise RuntimeError(f"处理器返回非法文件路径: {relative_path}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            destination.write_text(content, encoding="utf-8")
        else:
            raise RuntimeError(f"处理器返回 files 字段不支持的内容类型: {relative_path}")


def _handle_processor_json(payload: dict[str, Any], parse_root: Path) -> None:
    status = str(payload.get("status", "")).lower()
    if status in {"failed", "error"}:
        raise RuntimeError(f"PDF 处理器失败: {payload.get('error') or payload}")

    zip_url = payload.get("zip_url") or payload.get("result_url") or payload.get("download_url")
    if zip_url:
        _download_processor_zip(str(zip_url), parse_root)

    output_dir = payload.get("output_dir") or payload.get("result_dir")
    if output_dir:
        source_dir = Path(str(output_dir))
        if source_dir.resolve() != parse_root.resolve():
            _copy_tree_contents(source_dir, parse_root)

    markdown = payload.get("markdown") or payload.get("md_text")
    if isinstance(markdown, str) and markdown.strip():
        (parse_root / "result.md").write_text(markdown, encoding="utf-8")

    files = payload.get("files")
    if isinstance(files, dict):
        _write_processor_files(files, parse_root)


def _poll_processor_result(initial_payload: dict[str, Any], parse_root: Path) -> dict[str, Any]:
    poll_template = os.getenv("PDF_PROCESSOR_POLL_URL_TEMPLATE", "").strip()
    task_id = initial_payload.get("task_id") or initial_payload.get("job_id")
    status = str(initial_payload.get("status", "")).lower()
    if not poll_template or not task_id or status not in {"queued", "pending", "running", "processing"}:
        return initial_payload

    timeout = int(os.getenv("PDF_PROCESSOR_TIMEOUT_SECONDS", "3600"))
    interval = float(os.getenv("PDF_PROCESSOR_POLL_INTERVAL_SECONDS", "5"))
    deadline = time.time() + timeout
    last_payload = initial_payload
    while time.time() < deadline:
        poll_url = poll_template.format(task_id=task_id, job_id=task_id)
        resp = requests.get(poll_url, timeout=int(os.getenv("PDF_PROCESSOR_SUBMIT_TIMEOUT_SECONDS", "60")))
        if resp.status_code >= 400:
            raise RuntimeError(f"PDF 处理器轮询失败: HTTP {resp.status_code}, body={resp.text[:300]}")
        last_payload = resp.json()
        status = str(last_payload.get("status", "")).lower()
        if status in {"succeeded", "success", "done", "completed", "failed", "error"}:
            return last_payload
        time.sleep(interval)
    raise RuntimeError(f"PDF 处理器轮询超时: task_id={task_id}, last_payload={last_payload}")


def _build_processor_payload(pdf_path: Path, parse_root: Path, req: ProcessRequest, lang: str) -> dict[str, Any]:
    return {
        "input_path": str(pdf_path),
        "file_path": str(pdf_path),
        "output_dir": str(parse_root),
        "method": req.method,
        "lang": lang,
        "formula_enable": _str_to_bool(os.getenv("MINERU_FORMULA_ENABLE", "true"), True),
        "table_enable": _str_to_bool(os.getenv("MINERU_TABLE_ENABLE", "true"), True),
        **_processor_dump_flags(req),
    }


def _run_external_http_processor(pdf_path: Path, parse_root: Path, req: ProcessRequest, lang: str) -> Path:
    endpoint = os.getenv("PDF_PROCESSOR_ENDPOINT", "").strip()
    if not endpoint:
        raise RuntimeError("PDF_PROCESSOR_BACKEND=external-http 时必须配置 PDF_PROCESSOR_ENDPOINT")

    mode = (os.getenv("PDF_PROCESSOR_HTTP_MODE", "path").strip() or "path").lower()
    timeout = int(os.getenv("PDF_PROCESSOR_SUBMIT_TIMEOUT_SECONDS", "60"))
    payload = _build_processor_payload(pdf_path, parse_root, req, lang)
    logger.info("external http processor begin: endpoint={}, mode={}, payload={}", endpoint, mode, payload)

    if mode == "multipart":
        with pdf_path.open("rb") as fh:
            resp = requests.post(endpoint, data={k: str(v) for k, v in payload.items()}, files={"file": (pdf_path.name, fh, "application/pdf")}, timeout=timeout)
    else:
        resp = requests.post(endpoint, json=payload, timeout=timeout)

    if resp.status_code >= 400:
        raise RuntimeError(f"PDF 处理器调用失败: HTTP {resp.status_code}, body={resp.text[:500]}")

    content_type = resp.headers.get("content-type", "").lower()
    if "application/zip" in content_type or "application/octet-stream" in content_type:
        zip_path = parse_root.parent / "processor-response.zip"
        zip_path.write_bytes(resp.content)
        _safe_extract_zip(zip_path, parse_root)
        return _find_markdown_artifact(parse_root)

    try:
        payload = _poll_processor_result(resp.json(), parse_root)
    except ValueError:
        text = resp.text.strip()
        if not text:
            raise RuntimeError("PDF 处理器返回为空")
        (parse_root / "result.md").write_text(text, encoding="utf-8")
        return _find_markdown_artifact(parse_root)

    _handle_processor_json(payload, parse_root)
    return _find_markdown_artifact(parse_root)


def _run_external_command_processor(pdf_path: Path, parse_root: Path, req: ProcessRequest, lang: str) -> Path:
    template = os.getenv("PDF_PROCESSOR_COMMAND", "").strip()
    if not template:
        raise RuntimeError("PDF_PROCESSOR_BACKEND=external-command 时必须配置 PDF_PROCESSOR_COMMAND")
    payload = _build_processor_payload(pdf_path, parse_root, req, lang)
    format_values = {
        **payload,
        "input_pdf": str(pdf_path),
        "input_path": str(pdf_path),
        "file_path": str(pdf_path),
        "output_dir": str(parse_root),
        "method": req.method,
        "lang": lang,
    }
    cmd = template.format(**format_values)
    logger.info("external command processor begin: command={}", cmd)
    completed = subprocess.run(
        cmd,
        shell=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=int(os.getenv("PDF_PROCESSOR_TIMEOUT_SECONDS", "3600")),
    )
    if completed.returncode != 0:
        raise RuntimeError(
            "PDF 处理器命令失败: "
            f"exit={completed.returncode}, stdout_tail={completed.stdout[-2000:]}, stderr_tail={completed.stderr[-2000:]}"
        )
    if completed.stdout:
        logger.info("processor command stdout tail: {}", completed.stdout[-2000:])
    if completed.stderr:
        logger.info("processor command stderr tail: {}", completed.stderr[-2000:])
    return _find_markdown_artifact(parse_root)


def _run_local_mineru_processor(pdf_path: Path, parse_root: Path, req: ProcessRequest, lang: str) -> Path:
    backend = _parse_backend()
    formula_enable = _str_to_bool(os.getenv("MINERU_FORMULA_ENABLE", "true"), True)
    table_enable = _str_to_bool(os.getenv("MINERU_TABLE_ENABLE", "true"), True)
    dump_flags = _build_parse_dump_flags(req)
    logger.info(
        "parse begin: input={}, parse_root={}, backend={}, method={}, lang={}, formula_enable={}, table_enable={}, dump_flags={}",
        pdf_path,
        parse_root,
        backend,
        req.method,
        lang,
        formula_enable,
        table_enable,
        dump_flags,
    )

    cmd = [
        "mineru",
        "-p",
        str(pdf_path),
        "-o",
        str(parse_root),
        "-b",
        backend,
        "-f",
        "true" if formula_enable else "false",
        "-t",
        "true" if table_enable else "false",
    ]

    if backend == "pipeline" or backend.startswith("hybrid"):
        cmd.extend(["-m", req.method, "-l", lang])
    if _backend_uses_openai_server(backend):
        cmd.extend(["-u", _openai_server_url()])

    env = _build_parse_env(lang)
    with _parse_lock:
        completed = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    if completed.returncode != 0:
        raise RuntimeError(
            "MinerU 解析失败: "
            f"exit={completed.returncode}, stdout_tail={completed.stdout[-2000:]}, stderr_tail={completed.stderr[-2000:]}"
        )
    if completed.stdout:
        logger.info("mineru stdout tail: {}", completed.stdout[-2000:])
    if completed.stderr:
        logger.info("mineru stderr tail: {}", completed.stderr[-2000:])

    return _find_markdown_artifact(parse_root)


def _parse_pdf(pdf_path: Path, parse_root: Path, req: ProcessRequest, lang: str) -> Path:
    backend = _processor_backend()
    logger.info("pdf processor dispatch: backend={}, input={}, output_dir={}", backend, pdf_path, parse_root)
    if backend == "external-http":
        return _run_external_http_processor(pdf_path, parse_root, req, lang)
    if backend == "external-command":
        return _run_external_command_processor(pdf_path, parse_root, req, lang)
    if backend == "local-mineru":
        return _run_local_mineru_processor(pdf_path, parse_root, req, lang)
    raise RuntimeError(f"不支持的 PDF_PROCESSOR_BACKEND: {backend}")


def _generate_txt_artifact(md_file: Path) -> Path:
    txt_path = md_file.with_suffix(".txt")
    txt = markdown_to_text(md_file.read_text(encoding="utf-8", errors="ignore"))
    txt_path.write_text(txt, encoding="utf-8")
    logger.info("txt generated: path={}, size={} bytes", txt_path, txt_path.stat().st_size)
    return txt_path


def _prune_parse_artifacts(parse_root: Path, source_pdf: Path, req: ProcessRequest) -> None:
    removed: list[str] = []
    for file_path in parse_root.rglob("*"):
        if not file_path.is_file():
            continue
        name = file_path.name
        should_remove = False
        if not req.dump_middle_json and name.endswith("_middle.json"):
            should_remove = True
        elif not req.dump_model_output and name.endswith("_model.json"):
            should_remove = True
        elif not req.dump_content_list and (
            name.endswith("_content_list.json") or name.endswith("_content_list_v2.json")
        ):
            should_remove = True
        elif not req.dump_orig_pdf and name == source_pdf.name:
            should_remove = True

        if should_remove:
            file_path.unlink()
            removed.append(file_path.relative_to(parse_root).as_posix())

    if removed:
        logger.info("artifact prune applied: removed_files={}", removed)


def _package_parse_artifacts(parse_root: Path, zip_path: Path) -> None:
    files = sorted(path for path in parse_root.rglob("*") if path.is_file())
    if not files:
        raise RuntimeError("压缩失败：未找到解析产物")

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for file_path in files:
            archive.write(file_path, arcname=file_path.relative_to(parse_root).as_posix())

    logger.info(
        "zip generated: path={}, size={} bytes, file_count={}",
        zip_path,
        zip_path.stat().st_size,
        len(files),
    )


def _build_object_key(filename: str) -> str:
    storage_type = (_get_env("STORAGE_TYPE", default="aliyun-oss").strip() or "aliyun-oss").lower()
    tenant_id = _get_env("STORAGE_TENANT_ID", "OSS_TENANT_ID", default="0").strip() or "0"
    user_id = _get_env("STORAGE_USER_ID", "OSS_USER_ID").strip()
    if storage_type == "minio-s3":
        prefix = _get_env("MINIO_TENANT_PATH_PREFIX", default="tenant/").strip() or "tenant/"
    else:
        prefix = _get_env("ALIYUN_OSS_TENANT_PATH_PREFIX", default="tenant/").strip() or "tenant/"
    year_month = datetime.now().strftime("%Y-%m")

    source_path = Path(filename)
    stem = source_path.stem
    suffix = source_path.suffix
    unique_filename = f"{stem}_{uuid.uuid4()}{suffix}"

    prefix = prefix.strip("/")
    return f"{prefix}/{tenant_id}/{year_month}/{user_id}/{unique_filename}"


def _build_uploader() -> OSSUploader | MinIOUploader:
    storage_type = (_get_env("STORAGE_TYPE", default="aliyun-oss").strip() or "aliyun-oss").lower()
    if storage_type == "minio-s3":
        return MinIOUploader()
    if storage_type == "aliyun-oss":
        return OSSUploader()
    raise RuntimeError(f"不支持的 STORAGE_TYPE: {storage_type}")


def _process(job_id: str, req: ProcessRequest) -> None:
    try:
        logger.info(
            "job start: job_id={}, request_id={}, file_url={}, callback_url={}, method={}, lang={}, dump_middle_json={}, dump_model_output={}, dump_orig_pdf={}, dump_content_list={}",
            job_id,
            req.request_id,
            req.file_url,
            req.callback_url,
            req.method,
            req.lang,
            req.dump_middle_json,
            req.dump_model_output,
            req.dump_orig_pdf,
            req.dump_content_list,
        )
        _update_job(job_id, status="running", error=None)

        work_root = Path(os.getenv("JOB_WORK_ROOT", "/work/jobs")) / job_id
        download_dir = work_root / "download"
        parse_dir = work_root / "parse"
        output_dir = work_root / "output"
        download_dir.mkdir(parents=True, exist_ok=True)
        parse_dir.mkdir(parents=True, exist_ok=True)
        output_dir.mkdir(parents=True, exist_ok=True)
        logger.info("job paths ready: work_root={}, download_dir={}, parse_dir={}, output_dir={}", work_root, download_dir, parse_dir, output_dir)

        source_filename = _filename_from_url(req.file_url, default_name="input.pdf")
        source_stem = Path(source_filename).stem or "input"
        logger.info("job source filename resolved: source_filename={}, source_stem={}", source_filename, source_stem)

        input_pdf = download_dir / source_filename
        _download_pdf(req.file_url, input_pdf)

        lang = req.lang or os.getenv("MINERU_DEFAULT_LANG", "ch")
        md_file = _parse_pdf(input_pdf, parse_dir, req, lang)
        txt_file = _generate_txt_artifact(md_file)
        _prune_parse_artifacts(parse_dir, input_pdf, req)

        final_zip = output_dir / f"{source_stem}.zip"
        _package_parse_artifacts(parse_dir, final_zip)

        uploader = _build_uploader()
        zip_key = _build_object_key(final_zip.name)
        logger.info(
            "storage upload begin: storage_type={}, zip_path={}, zip_key={}, md_path={}, txt_path={}",
            uploader.storage_type,
            final_zip,
            zip_key,
            md_file,
            txt_file,
        )
        zip_meta = uploader.upload_file(final_zip, zip_key)
        logger.info("storage upload success: zip_storage_uri={}, zip_url={}", zip_meta["storage_uri"], zip_meta["url"])

        result = {
            "job_id": job_id,
            "request_id": req.request_id,
            "status": "succeeded",
            "storage_type": uploader.storage_type,
            "zip_url": zip_meta["url"],
            "zip_storage_uri": zip_meta["storage_uri"],
            "zip_oss_uri": zip_meta["storage_uri"],
            "finished_at": now_iso(),
        }

        _update_job(job_id, status="succeeded", result=result, error=None)
        logger.info(
            "job succeeded: job_id={}, request_id={}, zip_url={}, callback_url={}",
            job_id,
            req.request_id,
            result["zip_url"],
            req.callback_url,
        )
        _callback(req.callback_url, result)
        logger.info("job callback completed: job_id={}, callback_url={}", job_id, req.callback_url)
    except Exception as exc:
        logger.exception(exc)
        fail = {
            "job_id": job_id,
            "request_id": req.request_id,
            "status": "failed",
            "error": str(exc),
            "finished_at": now_iso(),
        }
        _update_job(job_id, status="failed", error=str(exc), result=fail)
        logger.error(
            "job failed: job_id={}, request_id={}, error={}, callback_url={}",
            job_id,
            req.request_id,
            str(exc),
            req.callback_url,
        )
        try:
            logger.info("job failure callback begin: job_id={}, callback_url={}", job_id, req.callback_url)
            _callback(req.callback_url, fail)
            logger.info("job failure callback completed: job_id={}, callback_url={}", job_id, req.callback_url)
        except Exception as callback_exc:
            logger.exception("job failure callback failed: job_id={}, error={}", job_id, callback_exc)


@app.on_event("startup")
def startup_event() -> None:
    _ensure_runtime_env()
    processor_backend = _processor_backend()
    mineru_backend = _parse_backend()
    logger.info(
        "runtime ready: processor_backend={}, processor_endpoint={}, processor_health_url={}, mineru_backend={}, openai_server_url={}",
        processor_backend,
        os.getenv("PDF_PROCESSOR_ENDPOINT"),
        os.getenv("PDF_PROCESSOR_HEALTH_URL"),
        mineru_backend,
        os.getenv("MINERU_OPENAI_SERVER_URL"),
    )
    if processor_backend == "local-mineru":
        logger.info(
            "local mineru runtime: gpu_id={}, device={}, raw_device={}, vram={}, source={}, vl_model={}",
            os.getenv("GPU_ID"),
            os.getenv("MINERU_DEVICE_MODE"),
            os.getenv("MINERU_DEVICE"),
            os.getenv("MINERU_VIRTUAL_VRAM_SIZE"),
            os.getenv("MINERU_MODEL_SOURCE"),
            os.getenv("MINERU_VL_MODEL_NAME"),
        )
    logger.info("processor preload begin")
    _preload_models()
    logger.info("processor preload finished")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    processor_backend = _processor_backend()
    if processor_backend == "local-mineru":
        backend = _parse_backend()
        if _backend_uses_openai_server(backend):
            ok, detail = _probe_openai_server(timeout=3)
            if not ok:
                raise HTTPException(status_code=503, detail=f"local openai server not ready: {detail}")
    elif processor_backend == "external-http":
        ok, detail = _probe_external_processor(timeout=3)
        if not ok:
            raise HTTPException(status_code=503, detail=f"external processor not ready: {detail}")
    return {"status": "ok", "time": now_iso(), "processor_backend": processor_backend}


@app.post("/v1/process")
def process(req: ProcessRequest, background_tasks: BackgroundTasks) -> dict[str, str]:
    if not req.file_url.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="file_url 必须是 http/https URL")
    if not req.callback_url.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="callback_url 必须是 http/https URL")

    job_id = str(uuid.uuid4())
    now = now_iso()
    _save_job(
        JobStatus(
            job_id=job_id,
            status="queued",
            created_at=now,
            updated_at=now,
            file_url=req.file_url,
            callback_url=req.callback_url,
            request_id=req.request_id,
        )
    )
    background_tasks.add_task(_process, job_id, req)
    return {"job_id": job_id, "status": "queued"}


@app.get("/v1/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    with _jobs_lock:
        job = _jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    return job.model_dump()
