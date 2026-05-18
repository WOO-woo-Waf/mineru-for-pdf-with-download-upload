#!/usr/bin/env python3
# 仅使用示例：
# 1) 启动本地回调服务（可选）
# 2) 提交解析任务
# 3) 查询任务状态

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import requests


def submit_job(service_base: str, file_url: str, callback_url: str, request_id: str, method: str, lang: str) -> str:
    payload = {
        "file_url": file_url,
        "callback_url": callback_url,
        "request_id": request_id,
        "method": method,
        "lang": lang,
    }
    resp = requests.post(f"{service_base}/v1/process", json=payload, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    print("提交结果:")
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return data["job_id"]


def query_job(service_base: str, job_id: str) -> dict[str, Any]:
    resp = requests.get(f"{service_base}/v1/jobs/{job_id}", timeout=20)
    resp.raise_for_status()
    data = resp.json()
    print("任务状态:")
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return data


def run_callback_server(host: str, port: int) -> None:
    class CallbackHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            if self.path != "/callback/mineru":
                self.send_response(404)
                self.end_headers()
                return

            content_length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(content_length) if content_length > 0 else b"{}"
            try:
                payload = json.loads(body.decode("utf-8"))
            except Exception:
                payload = {"raw": body.decode("utf-8", errors="ignore")}

            print("收到回调:")
            print(json.dumps(payload, ensure_ascii=False, indent=2))

            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(b'{"ok": true}')

        def log_message(self, format: str, *args: Any) -> None:
            return

    print(f"回调服务启动: http://{host}:{port}/callback/mineru")
    server = HTTPServer((host, port), CallbackHandler)
    server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description="MinerU PDF 业务服务调用示例（不自动执行线上任务）")
    sub = parser.add_subparsers(dest="cmd", required=True)

    run_cb = sub.add_parser("run-callback", help="启动本地回调接收服务")
    run_cb.add_argument("--host", default="0.0.0.0")
    run_cb.add_argument("--port", type=int, default=9000)

    submit = sub.add_parser("submit", help="提交任务")
    submit.add_argument("--service", default="http://YOUR_SERVER_PUBLIC_IP:18080")
    submit.add_argument("--file-url", required=True)
    submit.add_argument("--callback-url", required=True)
    submit.add_argument("--request-id", default="biz-20260226-001")
    submit.add_argument("--method", default="auto", choices=["auto", "txt", "ocr"])
    submit.add_argument("--lang", default="ch")

    status = sub.add_parser("status", help="查询任务状态")
    status.add_argument("--service", default="http://YOUR_SERVER_PUBLIC_IP:18080")
    status.add_argument("--job-id", required=True)

    args = parser.parse_args()

    if args.cmd == "run-callback":
        run_callback_server(args.host, args.port)
        return

    if args.cmd == "submit":
        submit_job(
            service_base=args.service.rstrip("/"),
            file_url=args.file_url,
            callback_url=args.callback_url,
            request_id=args.request_id,
            method=args.method,
            lang=args.lang,
        )
        return

    if args.cmd == "status":
        query_job(service_base=args.service.rstrip("/"), job_id=args.job_id)


if __name__ == "__main__":
    main()
