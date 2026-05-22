#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import shutil
import threading
import time
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import requests


class CallbackState:
    def __init__(self) -> None:
        self.payload: dict[str, Any] | None = None
        self.event = threading.Event()


def print_json(title: str, payload: Any) -> None:
    print(f"\n=== {title} ===")
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def check_health(name: str, url: str) -> dict[str, Any]:
    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    print_json(f"{name} health", data)
    return data


def run_callback_server(host: str, port: int, state: CallbackState) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path != "/callback/mineru":
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(b'{"ok": true}')

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/callback/mineru":
                self.send_response(404)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                payload = json.loads(body.decode("utf-8"))
            except Exception:
                payload = {"raw": body.decode("utf-8", errors="ignore")}
            state.payload = payload
            state.event.set()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(b'{"ok": true}')

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
            return

    server = ThreadingHTTPServer((host, port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def direct_processor_test(processor_base: str, job_work_dir: Path, local_pdf: Path, container_jobs_root: str) -> None:
    job_id = f"direct-{uuid.uuid4()}"
    host_job_dir = job_work_dir / job_id
    host_download_dir = host_job_dir / "download"
    host_parse_dir = host_job_dir / "parse"
    host_download_dir.mkdir(parents=True, exist_ok=True)
    host_parse_dir.mkdir(parents=True, exist_ok=True)

    copied_pdf = host_download_dir / local_pdf.name
    shutil.copy2(local_pdf, copied_pdf)

    container_pdf = f"{container_jobs_root.rstrip('/')}/{job_id}/download/{local_pdf.name}"
    container_parse = f"{container_jobs_root.rstrip('/')}/{job_id}/parse"
    payload = {
        "input_path": container_pdf,
        "file_path": container_pdf,
        "output_dir": container_parse,
        "method": "auto",
        "lang": "ch",
        "formula_enable": True,
        "table_enable": True,
        "dump_md": True,
        "dump_middle_json": True,
        "dump_model_output": True,
        "dump_orig_pdf": True,
        "dump_content_list": True,
    }
    resp = requests.post(f"{processor_base}/v1/process", json=payload, timeout=3600)
    if resp.status_code >= 400:
        raise RuntimeError(f"processor direct test failed: HTTP {resp.status_code}, body={resp.text[:1000]}")
    data = resp.json()
    print_json("processor direct result", data)

    md_files = sorted(host_parse_dir.rglob("*.md")) + sorted(host_parse_dir.rglob("*.markdown"))
    if not md_files:
        raise RuntimeError(f"processor direct test completed but no markdown file found under {host_parse_dir}")
    print(f"processor direct md: {md_files[0]}")


def submit_business_job(service_base: str, pdf_url: str, callback_url: str) -> str:
    payload = {
        "file_url": pdf_url,
        "callback_url": callback_url,
        "request_id": f"ascend-stack-{uuid.uuid4()}",
        "method": "auto",
        "lang": "ch",
        "dump_middle_json": True,
        "dump_model_output": True,
        "dump_orig_pdf": True,
        "dump_content_list": True,
    }
    resp = requests.post(f"{service_base}/v1/process", json=payload, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    print_json("business submit result", data)
    return data["job_id"]


def poll_business_job(service_base: str, job_id: str, timeout: int) -> dict[str, Any]:
    deadline = time.time() + timeout
    last: dict[str, Any] = {}
    while time.time() < deadline:
        resp = requests.get(f"{service_base}/v1/jobs/{job_id}", timeout=20)
        resp.raise_for_status()
        last = resp.json()
        status = last.get("status")
        print(f"job {job_id} status: {status}")
        if status in {"succeeded", "failed"}:
            return last
        time.sleep(5)
    raise TimeoutError(f"business job timeout: {job_id}, last={last}")


def download_and_check_zip(zip_url: str, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    zip_path = output_dir / f"result-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    with requests.get(zip_url, timeout=180, stream=True) as resp:
        resp.raise_for_status()
        with zip_path.open("wb") as fp:
            for chunk in resp.iter_content(chunk_size=65536):
                if chunk:
                    fp.write(chunk)
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
    print(f"zip downloaded: {zip_path}")
    print_json("zip entries", names[:50])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="业务容器 + 昇腾处理容器联动测试")
    parser.add_argument("--service-base", default="http://127.0.0.1:18080")
    parser.add_argument("--processor-base", default="http://127.0.0.1:18082")
    parser.add_argument("--job-work-dir", default="./temp/jobs")
    parser.add_argument("--container-jobs-root", default="/work/jobs")
    parser.add_argument("--local-pdf", default="", help="本地 PDF 路径；提供后会直测昇腾处理器 /v1/process")
    parser.add_argument("--pdf-url", default="", help="PDF URL；提供后会按原业务接口测试完整流程")
    parser.add_argument("--callback-host", default="0.0.0.0")
    parser.add_argument("--callback-port", type=int, default=19020)
    parser.add_argument("--callback-url", default="", help="留空时使用 http://host.docker.internal:<port>/callback/mineru")
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--download-result", action="store_true", help="完整流程成功后下载 zip_url 并列出内容")
    parser.add_argument("--out-dir", default="./temp/e2e-results")
    parser.add_argument("--skip-health", action="store_true")
    parser.add_argument("--skip-direct", action="store_true")
    parser.add_argument("--skip-business", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    service_base = args.service_base.rstrip("/")
    processor_base = args.processor_base.rstrip("/")
    job_work_dir = Path(args.job_work_dir).resolve()

    if not args.skip_health:
        check_health("business", f"{service_base}/healthz")
        check_health("ascend processor", f"{processor_base}/healthz")

    if not args.skip_direct and args.local_pdf:
        direct_processor_test(
            processor_base=processor_base,
            job_work_dir=job_work_dir,
            local_pdf=Path(args.local_pdf).resolve(),
            container_jobs_root=args.container_jobs_root,
        )
    elif not args.skip_direct:
        print("skip processor direct test: --local-pdf not provided")

    if args.skip_business:
        return 0
    if not args.pdf_url:
        print("skip business full-flow test: --pdf-url not provided")
        return 0

    state = CallbackState()
    server = run_callback_server(args.callback_host, args.callback_port, state)
    callback_url = args.callback_url or f"http://host.docker.internal:{args.callback_port}/callback/mineru"
    print(f"callback server listening: http://{args.callback_host}:{args.callback_port}/callback/mineru")
    print(f"callback url submitted to business container: {callback_url}")
    try:
        job_id = submit_business_job(service_base, args.pdf_url, callback_url)
        job = poll_business_job(service_base, job_id, args.timeout)
        print_json("business final job", job)
        if job.get("status") != "succeeded":
            raise RuntimeError(f"business job failed: {job}")

        got_callback = state.event.wait(timeout=30)
        if got_callback:
            print_json("callback payload", state.payload)
        else:
            print("warning: job succeeded but callback was not received within 30s")

        result = job.get("result") or {}
        zip_url = result.get("zip_url")
        if args.download_result and zip_url:
            download_and_check_zip(zip_url, Path(args.out_dir))
        return 0
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
