#!/usr/bin/env python3
"""Verify a prepared YOLO26 environment with one CPU-only inference.

This acceptance probe deliberately hides CUDA. Preparation can therefore run
beside semantic-model training without competing for VRAM. The real GPU smoke
remains a separate release gate after the semantic campaign releases the GPU.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


SCHEMA = "tfg.yolo26.prepared-runtime.v1"


class VerificationError(RuntimeError):
    """The prepared environment is incomplete or internally inconsistent."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _load_object(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise VerificationError(f"{label} not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise VerificationError(f"invalid {label}: {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise VerificationError(f"{label} must be a JSON object: {path}")
    return payload


def _system_site_packages_enabled(venv_root: Path) -> bool:
    config = venv_root / "pyvenv.cfg"
    if not config.is_file():
        raise VerificationError(f"venv configuration not found: {config}")
    for raw_line in config.read_text(encoding="utf-8").splitlines():
        key, separator, value = raw_line.partition("=")
        if separator and key.strip() == "include-system-site-packages":
            return value.strip().lower() == "true"
    raise VerificationError("venv does not declare include-system-site-packages")


def _package_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError as exc:
        raise VerificationError(f"required package is not installed: {name}") from exc


def verify_prepared_runtime(
    *,
    venv_root: Path,
    weights: Path,
    lock_path: Path,
    expected_ultralytics: str,
    image_size: int,
    expected_numpy: str = "1.26.4",
    model_factory: Callable[[str], Any] | None = None,
    image_factory: Callable[[int], Any] | None = None,
) -> dict[str, Any]:
    if _system_site_packages_enabled(venv_root):
        raise VerificationError("perception venv must not inherit Ubuntu/ROS packages")
    if not weights.is_file() or weights.stat().st_size <= 0:
        raise VerificationError(f"YOLO26 weights are missing or empty: {weights}")
    if image_size < 32 or image_size % 32 != 0:
        raise VerificationError("image size must be a positive multiple of 32")

    lock = _load_object(lock_path, "perception environment lock")
    if lock.get("schema") != "tfg.yolo26.python-env-lock.v1":
        raise VerificationError("unexpected perception environment lock schema")
    resolved = lock.get("resolved")
    if not isinstance(resolved, dict):
        raise VerificationError("perception environment lock has no resolved versions")
    actual_ultralytics = _package_version("ultralytics")
    if actual_ultralytics != expected_ultralytics:
        raise VerificationError(
            "Ultralytics version mismatch: "
            f"expected {expected_ultralytics}, found {actual_ultralytics}"
        )
    if str(resolved.get("ultralytics") or "") != actual_ultralytics:
        raise VerificationError("environment lock does not match installed Ultralytics")
    actual_numpy = _package_version("numpy")
    if actual_numpy != expected_numpy:
        raise VerificationError(
            f"NumPy version mismatch: expected {expected_numpy}, found {actual_numpy}"
        )
    if str(lock.get("requested_numpy_spec") or "") != f"numpy=={expected_numpy}":
        raise VerificationError("environment lock does not attest the NumPy ABI pin")
    if str(resolved.get("numpy") or "") != actual_numpy:
        raise VerificationError("environment lock does not match installed NumPy")
    venv_contract = lock.get("venv")
    if (
        not isinstance(venv_contract, dict)
        or venv_contract.get("system_site_packages") is not False
    ):
        raise VerificationError("environment lock does not attest venv isolation")

    if model_factory is None or image_factory is None:
        import numpy as np
        from ultralytics import YOLO

        def blank_image(size: int) -> Any:
            return np.zeros((size, size, 3), dtype=np.uint8)

        model_factory = YOLO
        image_factory = blank_image

    model = model_factory(str(weights))
    image = image_factory(image_size)
    started = time.perf_counter()
    results = model.predict(
        source=image,
        imgsz=image_size,
        device="cpu",
        verbose=False,
    )
    latency_ms = (time.perf_counter() - started) * 1000.0
    if not isinstance(results, list) or len(results) != 1:
        raise VerificationError("YOLO26 acceptance inference returned an invalid batch")
    result = results[0]
    if not hasattr(result, "boxes") or not hasattr(result, "orig_shape"):
        raise VerificationError(
            "YOLO26 acceptance inference returned an invalid result"
        )

    return {
        "schema": SCHEMA,
        "ok": True,
        "verified_at": _utc_now(),
        "execution": {
            "device": "cpu",
            "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES", ""),
            "image_size": image_size,
            "latency_ms": round(latency_ms, 3),
            "detections": len(result.boxes),
        },
        "environment": {
            "python": sys.version.split()[0],
            "venv": str(venv_root.resolve()),
            "system_site_packages": False,
            "versions": {
                name: _package_version(name)
                for name in ("ultralytics", "torch", "numpy", "opencv-python")
            },
        },
        "weights": {
            "path": str(weights.resolve()),
            "bytes": weights.stat().st_size,
            "sha256": _sha256(weights),
        },
        "lock": {
            "path": str(lock_path.resolve()),
            "sha256": _sha256(lock_path),
        },
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--venv", type=Path, required=True)
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--lock", dest="lock_path", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--expected-ultralytics", default="8.4.92")
    parser.add_argument("--expected-numpy", default="1.26.4")
    parser.add_argument("--image-size", type=int, default=64)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = verify_prepared_runtime(
            venv_root=args.venv,
            weights=args.weights,
            lock_path=args.lock_path,
            expected_ultralytics=args.expected_ultralytics,
            expected_numpy=args.expected_numpy,
            image_size=args.image_size,
        )
    except (OSError, VerificationError) as exc:
        report = {
            "schema": SCHEMA,
            "ok": False,
            "verified_at": _utc_now(),
            "error": str(exc),
        }
        _write_atomic(args.report, report)
        print(json.dumps(report, ensure_ascii=True), file=sys.stderr)
        return 1
    _write_atomic(args.report, report)
    print(json.dumps(report, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
