#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import requests


# =========================
# 一键运行固定配置（按你当前环境写死）
# =========================
SERVICE_BASE = "http://58.241.42.205:11451"
LOCAL_PUBLIC_IP = "39.103.56.106"
CALLBACK_PORT = 9000
CALLBACK_URL = f"https://bz-ai-server-dev.maas.com.cn/fjreportapi/api/case-select/findCase"

# md_url http://fujian-public.oss-cn-beijing.aliyuncs.com/tenant%2F0%2F2026-02%2F%2F%E5%88%91%E4%BA%8B%E7%94%B3%E8%AF%89%E4%B8%AD%E8%AF%B7%E4%B6-86632dfb-7378-4471-ba5c-bb3765ef2a13_1fa87aad-527f-4d62-b17c-29a381a99b78.md?OSSAccessKeyId=LTAI4G4tWWpJ364vp4wzdcGg&Expires=1772180981&Signature=J5%2Bjea3REC%2FhwV2WM9MsTSkW5Ss%3D
# oss_md http://fujian-public.oss-cn-beijing.aliyuncs.com/tenant/0/2026-02/刑事申诉书-86632dfb-7378-4471-ba5c-bb3765ef2a13_1fa87aad-527f-4d62-b17c-29a381a99b78.md
# http://fujian-public.oss-cn-beijing.aliyuncs.com/tenant/0/2026-02//刑事申诉书-86632dfb-7378-4471-ba5c-bb3765ef2a13_1fa87aad-527f-4d62-b17c-29a381a99b78.md
# 你可以改成任意可访问 PDF URL
PDF_URL = "https://server-zs.oss-cn-beijing.aliyuncs.com/tenant/0/2026-01/0/刑事申诉书-86632dfb-7378-4471-ba5c-bb3765ef2a13.pdf"

# 是否自动下载 md/txt。你说“链接留着我自己调”，默认关闭。
AUTO_DOWNLOAD = False
OUT_DIR = "./e2e_downloads"

# 等待回调超时时间（秒）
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


def main() -> int:
    service_base = SERVICE_BASE.rstrip("/")
    callback_url = CALLBACK_URL
    request_id = f"e2e-{uuid.uuid4()}"

    state = CallbackState()
    server = run_callback_server("0.0.0.0", CALLBACK_PORT, state)
    print(f"回调服务已启动: {callback_url}")
    print(f"提交服务地址: {service_base}")
    print(f"PDF URL: {PDF_URL}")

    try:
        submit_job(service_base, PDF_URL, callback_url, request_id)
        print(f"等待回调，超时 {WAIT_TIMEOUT_SECONDS}s ...")
        ok = state.event.wait(timeout=WAIT_TIMEOUT_SECONDS)
        if not ok:
            raise TimeoutError("等待回调超时")

        payload = state.payload or {}
        print("收到回调:")
        print(json.dumps(payload, ensure_ascii=False, indent=2))

        if payload.get("status") != "succeeded":
            raise RuntimeError(f"任务失败: {payload}")

        md_url = payload.get("md_url")
        txt_url = payload.get("txt_url")
        if not md_url or not txt_url:
            raise RuntimeError("回调缺少 md_url 或 txt_url")

        print("\n=== 结果链接（保留给你手动调）===")
        print("md_url:", md_url)
        print("txt_url:", txt_url)

        if AUTO_DOWNLOAD:
            out_dir = Path(OUT_DIR)
            ts = time.strftime("%Y%m%d-%H%M%S")
            md_path = out_dir / f"result-{ts}.md"
            txt_path = out_dir / f"result-{ts}.txt"

            download_file(md_url, md_path)
            download_file(txt_url, txt_path)

            print(f"下载完成: {md_path}")
            print(f"下载完成: {txt_path}")
        else:
            print("AUTO_DOWNLOAD=False，未自动下载文件。")
        return 0
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
