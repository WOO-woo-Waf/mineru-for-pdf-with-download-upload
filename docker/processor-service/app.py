#!/usr/bin/env python3
from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from loguru import logger
from pydantic import BaseModel, Field


class ProcessRequest(BaseModel):
    input_path: str | None = Field(default=None)
    file_path: str | None = Field(default=None)
    output_dir: str
    method: str = "auto"
    lang: str = "ch"
    formula_enable: bool = True
    table_enable: bool = True
    dump_md: bool = True
    dump_middle_json: bool = True
    dump_model_output: bool = True
    dump_orig_pdf: bool = True
    dump_content_list: bool = True


app = FastAPI(title="MinerU PDF Processor Adapter", version="0.1.0")


def _parse_backend() -> str:
    return os.getenv("MINERU_PROCESSOR_PARSE_BACKEND", "pipeline").strip() or "pipeline"


def _build_env(req: ProcessRequest) -> dict[str, str]:
    env = os.environ.copy()
    env["MINERU_DEFAULT_LANG"] = req.lang
    env["MINERU_FORMULA_ENABLE"] = "true" if req.formula_enable else "false"
    env["MINERU_TABLE_ENABLE"] = "true" if req.table_enable else "false"
    if env.get("MINERU_MODEL_SOURCE") is None:
        env["MINERU_MODEL_SOURCE"] = "local"
    return env


def _build_mineru_command(input_pdf: Path, output_dir: Path, req: ProcessRequest) -> list[str]:
    backend = _parse_backend()
    cmd = [
        "mineru",
        "-p",
        str(input_pdf),
        "-o",
        str(output_dir),
        "-b",
        backend,
        "-f",
        "true" if req.formula_enable else "false",
        "-t",
        "true" if req.table_enable else "false",
    ]
    if backend == "pipeline" or backend.startswith("hybrid"):
        cmd.extend(["-m", req.method, "-l", req.lang])
    if backend.endswith("http-client") and os.getenv("MINERU_PROCESSOR_OPENAI_SERVER_URL"):
        cmd.extend(["-u", os.environ["MINERU_PROCESSOR_OPENAI_SERVER_URL"]])
    return cmd


def _run_command(command: str, env: dict[str, str]) -> None:
    logger.info("processor command begin: {}", command)
    completed = subprocess.run(
        command,
        shell=True,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=int(os.getenv("MINERU_PROCESSOR_TIMEOUT_SECONDS", "3600")),
    )
    if completed.stdout:
        logger.info("processor stdout tail: {}", completed.stdout[-2000:])
    if completed.stderr:
        logger.info("processor stderr tail: {}", completed.stderr[-2000:])
    if completed.returncode != 0:
        raise RuntimeError(
            "processor command failed: "
            f"exit={completed.returncode}, stdout_tail={completed.stdout[-2000:]}, stderr_tail={completed.stderr[-2000:]}"
        )


def _run_mineru(input_pdf: Path, output_dir: Path, req: ProcessRequest) -> None:
    env = _build_env(req)
    template = os.getenv("MINERU_PROCESSOR_COMMAND_TEMPLATE", "").strip()
    if template:
        command = template.format(
            input_pdf=shlex.quote(str(input_pdf)),
            input_path=shlex.quote(str(input_pdf)),
            file_path=shlex.quote(str(input_pdf)),
            output_dir=shlex.quote(str(output_dir)),
            method=shlex.quote(req.method),
            lang=shlex.quote(req.lang),
        )
        _run_command(command, env)
        return

    cmd = _build_mineru_command(input_pdf, output_dir, req)
    logger.info("mineru processor begin: {}", " ".join(shlex.quote(part) for part in cmd))
    completed = subprocess.run(
        cmd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=int(os.getenv("MINERU_PROCESSOR_TIMEOUT_SECONDS", "3600")),
    )
    if completed.stdout:
        logger.info("mineru stdout tail: {}", completed.stdout[-2000:])
    if completed.stderr:
        logger.info("mineru stderr tail: {}", completed.stderr[-2000:])
    if completed.returncode != 0:
        raise RuntimeError(
            "mineru failed: "
            f"exit={completed.returncode}, stdout_tail={completed.stdout[-2000:]}, stderr_tail={completed.stderr[-2000:]}"
        )


def _find_markdown(output_dir: Path) -> Path:
    md_files = [path for path in output_dir.rglob("*") if path.is_file() and path.suffix.lower() in {".md", ".markdown"}]
    if not md_files:
        raise RuntimeError(f"processor completed but no markdown artifact found in {output_dir}")
    return max(md_files, key=lambda path: path.stat().st_size)


@app.get("/healthz")
def healthz() -> dict[str, Any]:
    return {
        "status": "ok",
        "backend": _parse_backend(),
        "has_mineru_command_template": bool(os.getenv("MINERU_PROCESSOR_COMMAND_TEMPLATE", "").strip()),
    }


@app.post("/v1/process")
def process(req: ProcessRequest) -> dict[str, Any]:
    input_value = req.input_path or req.file_path
    if not input_value:
        raise HTTPException(status_code=400, detail="input_path/file_path is required")

    input_pdf = Path(input_value).resolve()
    output_dir = Path(req.output_dir).resolve()
    if not input_pdf.is_file():
        raise HTTPException(status_code=400, detail=f"input file not found: {input_pdf}")
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        _run_mineru(input_pdf, output_dir, req)
        md_file = _find_markdown(output_dir)
        return {
            "status": "succeeded",
            "output_dir": str(output_dir),
            "md_file": str(md_file),
        }
    except Exception as exc:
        logger.exception(exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc
