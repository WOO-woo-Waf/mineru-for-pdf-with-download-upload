#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def _target_has_files(path: Path) -> bool:
    return path.exists() and any(path.iterdir())


def _copy_tree(src: Path, dst: Path) -> None:
    if not src.exists():
        raise FileNotFoundError(f"source path not found: {src}")
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dst / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            shutil.copy2(item, target)


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_pipeline_source(config_path: Path) -> Path:
    payload = _load_json(config_path)
    models_dir = payload.get("models-dir", {})
    candidate = models_dir.get("pipeline")
    if candidate:
        path = Path(candidate)
        if path.exists():
            return path

    fallback_candidates = [
        Path("/root/.cache/modelscope/hub"),
        Path("/root/.cache/huggingface/hub"),
    ]
    for base in fallback_candidates:
        if not base.exists():
            continue
        kit_dirs = sorted(base.rglob("PDF-Extract-Kit*"))
        if kit_dirs:
            return kit_dirs[0]
        matches = sorted(base.rglob("*.onnx"))
        if matches:
            return matches[0].parent.parent if matches[0].parent.parent.exists() else matches[0].parent
    raise RuntimeError("failed to locate downloaded pipeline model directory")


def _download_pipeline(source: str, models_root: Path, force: bool = False) -> dict[str, str]:
    target = models_root / "pipeline"
    target.mkdir(parents=True, exist_ok=True)
    if not force and _target_has_files(target):
        return {"source": "local", "target": str(target), "skipped": "true"}

    with tempfile.TemporaryDirectory(prefix="mineru-pipeline-") as tmpdir:
        config_path = Path(tmpdir) / "mineru.json"
        env = os.environ.copy()
        env["MINERU_MODEL_SOURCE"] = source
        env["MINERU_TOOLS_CONFIG_JSON"] = str(config_path)
        subprocess.run(
            ["mineru-models-download", "-m", "pipeline"],
            check=True,
            env=env,
        )
        source_dir = _resolve_pipeline_source(config_path)
        if source_dir.resolve() != target.resolve():
            _copy_tree(source_dir, target)

    return {"source": source, "target": str(target)}


def _download_from_hf(repo_id: str, target: Path) -> str:
    from huggingface_hub import snapshot_download

    path = snapshot_download(
        repo_id=repo_id,
        local_dir=str(target),
        local_dir_use_symlinks=False,
        resume_download=True,
    )
    return path


def _download_from_modelscope(repo_id: str, target: Path) -> str:
    from modelscope.hub.snapshot_download import snapshot_download

    path = snapshot_download(
        model_id=repo_id,
        local_dir=str(target),
        local_files_only=False,
    )
    return path


def _download_vlm(source: str, repo_id: str, models_root: Path, force: bool = False) -> dict[str, str]:
    target = models_root / "vlm"
    target.mkdir(parents=True, exist_ok=True)
    if not force and _target_has_files(target):
        return {"source": "local", "repo_id": repo_id, "target": str(target), "skipped": "true"}

    candidates = []
    normalized = repo_id.strip()
    if normalized:
        candidates.append(normalized)
        if "/" in normalized:
            org, name = normalized.split("/", 1)
            candidates.append(f"{org.lower()}/{name}")
            candidates.append(f"{org.upper()}/{name}")
            candidates.append(f"OpenDataLab/{name}")
            candidates.append(f"opendatalab/{name}")

    last_error: Exception | None = None
    for candidate in dict.fromkeys(candidates):
        try:
            if source == "modelscope":
                _download_from_modelscope(candidate, target)
                actual_source = "modelscope"
            else:
                _download_from_hf(candidate, target)
                actual_source = "huggingface"
            return {"source": actual_source, "repo_id": candidate, "target": str(target)}
        except Exception as exc:  # pragma: no cover - best effort fallback
            last_error = exc
            try:
                _download_from_hf(candidate, target)
                return {"source": "huggingface", "repo_id": candidate, "target": str(target)}
            except Exception as hf_exc:  # pragma: no cover - best effort fallback
                last_error = hf_exc

    raise RuntimeError(f"failed to download VLM model {repo_id!r}: {last_error}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Download MinerU pipeline and VLM models to a local models directory.")
    parser.add_argument("--models-root", default="/models")
    parser.add_argument("--source", default=os.getenv("MINERU_MODEL_DOWNLOAD_SOURCE", "modelscope"))
    parser.add_argument(
        "--vl-model-name",
        default=os.getenv("MINERU_VL_MODEL_NAME", "OpenDataLab/MinerU2.5-Pro-2604-1.2B"),
    )
    parser.add_argument("--skip-pipeline", action="store_true")
    parser.add_argument("--skip-vlm", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    models_root = Path(args.models_root).resolve()
    models_root.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, dict[str, str]] = {}
    if not args.skip_pipeline:
        manifest["pipeline"] = _download_pipeline(args.source, models_root, force=args.force)
    if not args.skip_vlm:
        manifest["vlm"] = _download_vlm(args.source, args.vl_model_name, models_root, force=args.force)

    manifest_path = models_root / "download-manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
