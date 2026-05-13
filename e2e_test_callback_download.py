#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import json
import threading
import time
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import requests


# 固定配置示例，按实际环境修改。
SERVICE_BASE = "http://58.241.42.205:11451"
LOCAL_PUBLIC_IP = "125.64.43.8"
CALLBACK_PORT = 9020
CALLBACK_URL = "https://bz-ai-server-dev.maas.com.cn/fjreportapi/api/case-select/findCase"
PDF_URL = "https://server-zs.oss-cn-beijing.aliyuncs.com/tenant/0/2026-01/0/刑事申诉书-86632dfb-7378-4471-ba5c-bb3765ef2a13.pdf"

# 默认只打印回调里的 zip_url；如需自动下载并解压，改为 True。
AUTO_DOWNLOAD = False
OUT_DIR = "./e2e_downloads"
WAIT_TIMEOUT_SECONDS = 900


class CallbackState:
    def __init__(self) -> None:
        self.payload: dict[str, Any] | None = None
        self.event = threading.Event()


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
            self.wfile.write(b'{"ok": true, "method": "GET"}')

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


def submit_job(service_base: str, file_url: str, callback_url: str, request_id: str) -> str:
    payload = {
        "file_url": file_url,
        "callback_url": callback_url,
        "request_id": request_id,
        "method": "auto",
        "lang": "ch",
    }
    resp = requests.post(f"{service_base}/v1/process", json=payload, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    job_id = data.get("job_id")
    if not job_id:
        raise RuntimeError(f"提交任务返回异常: {data}")
    print("提交成功:", json.dumps(data, ensure_ascii=False))
    return job_id


def download_file(url: str, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, timeout=120, stream=True) as resp:
        resp.raise_for_status()
        with output_path.open("wb") as fp:
            for chunk in resp.iter_content(chunk_size=65536):
                if chunk:
                    fp.write(chunk)


def extract_zip(zip_path: Path, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as archive:
        archive.extractall(output_dir)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="MinerU 回调下载测试脚本")
    parser.add_argument("--service-base", default=SERVICE_BASE, help="MinerU 服务地址")
    parser.add_argument("--callback-url", default="", help="提交给 MinerU 的回调地址；留空则按公网 IP + 端口自动拼接")
    parser.add_argument("--callback-host", default="0.0.0.0", help="本地回调服务监听地址")
    parser.add_argument("--callback-port", type=int, default=CALLBACK_PORT, help="本地回调服务监听端口")
    parser.add_argument("--public-ip", default=LOCAL_PUBLIC_IP, help="对外访问本机回调服务的 IP 或域名")
    parser.add_argument("--pdf-url", default=PDF_URL, help="待处理 PDF 地址")
    parser.add_argument("--auto-download", action="store_true", default=AUTO_DOWNLOAD, help="自动下载并解压回调返回的 zip_url")
    parser.add_argument("--out-dir", default=OUT_DIR, help="自动下载时的输出目录")
    parser.add_argument("--timeout", type=int, default=WAIT_TIMEOUT_SECONDS, help="等待回调超时时间（秒）")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    service_base = args.service_base.rstrip("/")
    callback_url = args.callback_url or f"http://{args.public_ip}:{args.callback_port}/callback/mineru"
    request_id = f"e2e-{uuid.uuid4()}"

    state = CallbackState()
    server = run_callback_server(args.callback_host, args.callback_port, state)
    print(f"回调服务已启动: http://{args.callback_host}:{args.callback_port}/callback/mineru")
    print(f"提交服务地址: {service_base}")
    print(f"提交给服务的回调地址: {callback_url}")
    print(f"PDF URL: {args.pdf_url}")
    if args.public_ip:
        print(f"本机公网 IP: {args.public_ip}")

    try:
        submit_job(service_base, args.pdf_url, callback_url, request_id)
        print(f"等待回调，超时 {args.timeout}s ...")
        ok = state.event.wait(timeout=args.timeout)
        if not ok:
            raise TimeoutError("等待回调超时")

        payload = state.payload or {}
        print("收到回调:")
        print(json.dumps(payload, ensure_ascii=False, indent=2))

        if payload.get("status") != "succeeded":
            raise RuntimeError(f"任务失败: {payload}")

        zip_url = payload.get("zip_url")
        if not zip_url:
            raise RuntimeError("回调缺少 zip_url")

        print("\n=== 结果链接 ===")
        print("zip_url:", zip_url)

        if args.auto_download:
            out_dir = Path(args.out_dir)
            ts = time.strftime("%Y%m%d-%H%M%S")
            zip_path = out_dir / f"result-{ts}.zip"
            extract_dir = out_dir / f"result-{ts}"

            download_file(zip_url, zip_path)
            extract_zip(zip_path, extract_dir)

            print(f"下载完成: {zip_path}")
            print(f"解压完成: {extract_dir}")
        else:
            print("AUTO_DOWNLOAD=False，未自动下载文件。")
        return 0
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
