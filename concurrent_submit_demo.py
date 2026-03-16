#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any

import requests


def submit_one(service_base: str, file_url: str, callback_url: str, method: str, lang: str, index: int) -> dict[str, Any]:
    request_id = f"batch-{index}-{uuid.uuid4()}"
    payload = {
        "file_url": file_url,
        "callback_url": callback_url,
        "request_id": request_id,
        "method": method,
        "lang": lang,
    }
    t0 = time.time()
    resp = requests.post(f"{service_base}/v1/process", json=payload, timeout=20)
    resp.raise_for_status()
    data = resp.json()
    return {
        "index": index,
        "file_url": file_url,
        "request_id": request_id,
        "job_id": data.get("job_id"),
        "submit_status": data.get("status"),
        "submit_ms": int((time.time() - t0) * 1000),
    }


def query_one(service_base: str, job_id: str) -> dict[str, Any]:
    resp = requests.get(f"{service_base}/v1/jobs/{job_id}", timeout=20)
    resp.raise_for_status()
    return resp.json()


def parse_iso(dt: str | None) -> datetime | None:
    if not dt:
        return None
    try:
        return datetime.fromisoformat(dt.replace("Z", "+00:00"))
    except Exception:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="并发提交 MinerU 任务并观察状态")
    parser.add_argument("--service", required=True, help="例如: http://58.241.42.205:11451")
    parser.add_argument("--callback-url", required=True, help="回调地址")
    parser.add_argument("--file-url", action="append", required=True, help="可重复传入多个 PDF URL")
    parser.add_argument("--method", default="auto", choices=["auto", "txt", "ocr"])
    parser.add_argument("--lang", default="ch")
    parser.add_argument("--submit-workers", type=int, default=8, help="并发提交线程数")
    parser.add_argument("--poll-interval", type=float, default=2.0, help="轮询间隔秒")
    parser.add_argument("--timeout", type=int, default=3600, help="总等待超时秒")
    args = parser.parse_args()

    service_base = args.service.rstrip("/")
    file_urls = args.file_url

    print("=== 并发提交开始 ===")
    print(f"service={service_base}")
    print(f"callback_url={args.callback_url}")
    print(f"任务数={len(file_urls)}, submit_workers={args.submit_workers}")

    submitted: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=args.submit_workers) as pool:
        futures = [
            pool.submit(
                submit_one,
                service_base,
                url,
                args.callback_url,
                args.method,
                args.lang,
                i,
            )
            for i, url in enumerate(file_urls, start=1)
        ]

        for fut in as_completed(futures):
            item = fut.result()
            submitted.append(item)
            print(
                f"[SUBMIT] idx={item['index']} job_id={item['job_id']} status={item['submit_status']} "
                f"submit_ms={item['submit_ms']} file_url={item['file_url']}"
            )

    submitted.sort(key=lambda x: x["index"])
    job_ids = [x["job_id"] for x in submitted if x.get("job_id")]
    if not job_ids:
        print("没有拿到 job_id，退出")
        return 2

    print("\n=== 开始轮询任务状态 ===")
    deadline = time.time() + args.timeout
    final: dict[str, dict[str, Any]] = {}

    while time.time() < deadline:
        all_done = True
        for item in submitted:
            job_id = item["job_id"]
            if not job_id or job_id in final:
                continue
            detail = query_one(service_base, job_id)
            status = detail.get("status")
            print(f"[POLL] idx={item['index']} job_id={job_id} status={status}")
            if status in {"succeeded", "failed"}:
                final[job_id] = detail
            else:
                all_done = False

        if all_done and len(final) == len(job_ids):
            break
        time.sleep(args.poll_interval)

    print("\n=== 汇总 ===")
    ok = 0
    fail = 0
    for item in submitted:
        job_id = item["job_id"]
        detail = final.get(job_id, {})
        status = detail.get("status", "timeout")
        if status == "succeeded":
            ok += 1
        elif status == "failed":
            fail += 1

        created_at = parse_iso(detail.get("created_at"))
        updated_at = parse_iso(detail.get("updated_at"))
        elapsed = None
        if created_at and updated_at:
            elapsed = (updated_at - created_at).total_seconds()

        print(
            json.dumps(
                {
                    "index": item["index"],
                    "job_id": job_id,
                    "status": status,
                    "elapsed_seconds": elapsed,
                    "error": detail.get("error"),
                    "md_url": (detail.get("result") or {}).get("md_url"),
                    "txt_url": (detail.get("result") or {}).get("txt_url"),
                },
                ensure_ascii=False,
            )
        )

    print(f"\n完成: succeeded={ok}, failed={fail}, timeout={len(job_ids) - ok - fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
