#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
from pathlib import Path
import zipfile

import requests


def download_file(url: str, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, timeout=300, stream=True) as resp:
        resp.raise_for_status()
        with output_path.open("wb") as fp:
            for chunk in resp.iter_content(chunk_size=65536):
                if chunk:
                    fp.write(chunk)


def extract_zip(zip_path: Path, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as archive:
        archive.extractall(output_dir)


def main() -> int:
    parser = argparse.ArgumentParser(description="下载并解压 MinerU 结果 ZIP，保留压缩包内相对路径。")
    parser.add_argument("--zip-url", help="回调中的 zip_url")
    parser.add_argument("--zip-file", help="本地 ZIP 文件路径")
    parser.add_argument("--output-dir", required=True, help="解压目标目录")
    parser.add_argument("--keep-zip", action="store_true", help="下载后保留 ZIP 文件")
    args = parser.parse_args()

    if bool(args.zip_url) == bool(args.zip_file):
        raise SystemExit("必须且只能提供 --zip-url 或 --zip-file 其中一个")

    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    if args.zip_url:
        zip_path = output_dir / "result.zip"
        download_file(args.zip_url, zip_path)
        print(f"下载完成: {zip_path}")
    else:
        zip_path = Path(args.zip_file).resolve()
        if not zip_path.is_file():
            raise SystemExit(f"ZIP 文件不存在: {zip_path}")

    extract_zip(zip_path, output_dir)
    print(f"解压完成: {output_dir}")

    if args.zip_url and not args.keep_zip:
        zip_path.unlink(missing_ok=True)
        print("已删除临时 ZIP 文件")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
