#!/usr/bin/env python3
"""Validate the pinned local YOLO26 baseline with real CUDA inference.

The probe is intentionally independent from dataset acceptance. It proves that
the pinned weights, isolated Python environment and NVIDIA runtime can execute
the detector at the deployment image size without downloading any artifact.
Accuracy and per-class promotion remain gated by the separately frozen lab
dataset.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


SCHEMA = "tfg.yolo26.gpu-runtime.v1"


class GpuVerificationError(RuntimeError):
    """The prepared YOLO26 runtime cannot satisfy the CUDA gate."""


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


def _percentile(values: list[float], percent: float) -> float:
    if not values:
        raise ValueError("percentile requires at least one value")
    ordered = sorted(values)
    rank = (percent / 100.0) * (len(ordered) - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    fraction = rank - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def verify_gpu_runtime(
    *,
    weights: Path,
    image_size: int,
    warmup_runs: int,
    measured_runs: int,
    max_p95_ms: float,
    min_free_vram_mib: int,
    model_factory: Callable[[str], Any] | None = None,
    image_factory: Callable[[int], Any] | None = None,
    torch_module: Any | None = None,
    clock: Callable[[], float] = time.perf_counter,
) -> dict[str, Any]:
    if not weights.is_file() or weights.stat().st_size <= 0:
        raise GpuVerificationError(f"YOLO26 weights are missing or empty: {weights}")
    if image_size < 32 or image_size % 32 != 0:
        raise GpuVerificationError("image size must be a positive multiple of 32")
    if warmup_runs < 1 or measured_runs < 1:
        raise GpuVerificationError("warmup and measured runs must be positive")
    if max_p95_ms <= 0 or min_free_vram_mib < 512:
        raise GpuVerificationError("invalid latency or VRAM safety gate")

    if torch_module is None:
        import torch as torch_module  # type: ignore[no-redef]
    cuda = torch_module.cuda
    if not cuda.is_available() or cuda.device_count() < 1:
        raise GpuVerificationError("PyTorch cannot access an NVIDIA CUDA device")

    if model_factory is None or image_factory is None:
        import numpy as np
        from ultralytics import YOLO

        def deterministic_image(size: int) -> Any:
            axis = np.arange(size, dtype=np.uint16)
            x = np.broadcast_to(axis, (size, size))
            y = x.T
            return np.stack(((x % 256), (y % 256), ((x + y) % 256)), axis=-1).astype(
                np.uint8
            )

        model_factory = YOLO
        image_factory = deterministic_image

    free_before, total_vram = cuda.mem_get_info(0)
    free_before_mib = int(free_before / (1024 * 1024))
    if free_before_mib < min_free_vram_mib:
        raise GpuVerificationError(
            f"only {free_before_mib} MiB VRAM free; "
            f"the gate requires {min_free_vram_mib} MiB"
        )

    cuda.reset_peak_memory_stats(0)
    model = model_factory(str(weights.resolve()))
    image = image_factory(image_size)
    predict_options = {
        "source": image,
        "imgsz": image_size,
        "device": 0,
        "verbose": False,
        "save": False,
        "stream": False,
    }
    for _ in range(warmup_runs):
        results = model.predict(**predict_options)
        if not isinstance(results, list) or len(results) != 1:
            raise GpuVerificationError("YOLO26 CUDA warmup returned an invalid batch")
    cuda.synchronize(0)

    latencies_ms: list[float] = []
    detections: list[int] = []
    for _ in range(measured_runs):
        started = clock()
        results = model.predict(**predict_options)
        cuda.synchronize(0)
        elapsed_ms = (clock() - started) * 1000.0
        if elapsed_ms < 0:
            raise GpuVerificationError("benchmark clock moved backwards")
        if not isinstance(results, list) or len(results) != 1:
            raise GpuVerificationError(
                "YOLO26 CUDA inference returned an invalid batch"
            )
        result = results[0]
        if not hasattr(result, "boxes") or not hasattr(result, "orig_shape"):
            raise GpuVerificationError(
                "YOLO26 CUDA inference returned an invalid result"
            )
        latencies_ms.append(elapsed_ms)
        detections.append(len(result.boxes))

    p95_ms = _percentile(latencies_ms, 95.0)
    if p95_ms > max_p95_ms:
        raise GpuVerificationError(
            f"CUDA p95 latency {p95_ms:.3f} ms exceeds {max_p95_ms:.3f} ms"
        )

    free_after, _ = cuda.mem_get_info(0)
    peak_allocated = int(cuda.max_memory_allocated(0) / (1024 * 1024))
    peak_reserved = int(cuda.max_memory_reserved(0) / (1024 * 1024))
    return {
        "schema": SCHEMA,
        "ok": True,
        "verified_at": _utc_now(),
        "scope": "cuda_runtime_baseline_not_dataset_acceptance",
        "execution": {
            "device": "cuda:0",
            "device_name": str(cuda.get_device_name(0)),
            "image_size": image_size,
            "warmup_runs": warmup_runs,
            "measured_runs": measured_runs,
            "latency_ms_mean": round(sum(latencies_ms) / len(latencies_ms), 3),
            "latency_ms_p50": round(_percentile(latencies_ms, 50.0), 3),
            "latency_ms_p95": round(p95_ms, 3),
            "fps": round(1000.0 / (sum(latencies_ms) / len(latencies_ms)), 3),
            "detections_per_run": detections,
        },
        "gpu": {
            "total_vram_mib": int(total_vram / (1024 * 1024)),
            "free_before_mib": free_before_mib,
            "free_after_mib": int(free_after / (1024 * 1024)),
            "peak_allocated_mib": peak_allocated,
            "peak_reserved_mib": peak_reserved,
            "minimum_free_gate_mib": min_free_vram_mib,
        },
        "environment": {
            "python": sys.version.split()[0],
            "ultralytics": importlib.metadata.version("ultralytics"),
            "torch": str(torch_module.__version__),
            "cuda_runtime": str(torch_module.version.cuda),
        },
        "weights": {
            "path": str(weights.resolve()),
            "bytes": weights.stat().st_size,
            "sha256": _sha256(weights),
        },
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--image-size", type=int, default=640)
    parser.add_argument("--warmup-runs", type=int, default=2)
    parser.add_argument("--measured-runs", type=int, default=8)
    parser.add_argument("--max-p95-ms", type=float, default=250.0)
    parser.add_argument("--min-free-vram-mib", type=int, default=1024)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = verify_gpu_runtime(
            weights=args.weights.expanduser().resolve(),
            image_size=args.image_size,
            warmup_runs=args.warmup_runs,
            measured_runs=args.measured_runs,
            max_p95_ms=args.max_p95_ms,
            min_free_vram_mib=args.min_free_vram_mib,
        )
    except (GpuVerificationError, OSError, RuntimeError) as exc:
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
