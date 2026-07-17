"""Benchmark YOLO26 inference using local weights and local images only.

Ultralytics is imported lazily after every input path has been validated. Model
identifiers, URLs, camera streams, and implicit downloads are not accepted.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

IMAGE_SUFFIXES = {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
REPORT_SCHEMA = "tfg.yolo26.backend-benchmark.v1"


class BenchmarkInputError(ValueError):
    """Raised when a benchmark input could trigger non-local behavior."""


@dataclass(frozen=True)
class BenchmarkResult:
    weights: str
    images: list[str]
    runs_per_image: int
    warmup_runs: int
    inferences: int
    latency_ms_p50: float
    latency_ms_p95: float
    latency_ms_mean: float
    fps: float

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": REPORT_SCHEMA,
            "ok": True,
            "weights": self.weights,
            "images": self.images,
            "runs_per_image": self.runs_per_image,
            "warmup_runs": self.warmup_runs,
            "inferences": self.inferences,
            "latency_ms_p50": round(self.latency_ms_p50, 6),
            "latency_ms_p95": round(self.latency_ms_p95, 6),
            "latency_ms_mean": round(self.latency_ms_mean, 6),
            "fps": round(self.fps, 6),
        }


def percentile(values: Sequence[float], percent: float) -> float:
    """Return an interpolated percentile for a non-empty sequence."""

    if not values:
        raise ValueError("percentile requires at least one value")
    if not 0.0 <= percent <= 100.0:
        raise ValueError("percent must be in [0, 100]")
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (percent / 100.0) * (len(ordered) - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return float(ordered[lower])
    fraction = rank - lower
    return float(ordered[lower] + (ordered[upper] - ordered[lower]) * fraction)


def _looks_remote(value: str) -> bool:
    lowered = value.strip().lower()
    return "://" in lowered or lowered.startswith(
        ("http:", "https:", "rtsp:", "rtmp:", "tcp:", "udp:")
    )


def resolve_local_weights(value: str | Path) -> Path:
    raw = str(value)
    if _looks_remote(raw):
        raise BenchmarkInputError("weights must be a local file, not a URL")
    path = Path(value).expanduser()
    if not path.is_file():
        raise BenchmarkInputError(
            "weights must be an existing local file; model names are not accepted"
        )
    return path.resolve()


def resolve_local_images(values: Iterable[str | Path]) -> list[Path]:
    discovered: list[Path] = []
    for value in values:
        raw = str(value)
        if _looks_remote(raw):
            raise BenchmarkInputError("images must be local files or directories")
        path = Path(value).expanduser()
        if path.is_dir():
            discovered.extend(
                candidate
                for candidate in path.rglob("*")
                if candidate.is_file() and candidate.suffix.lower() in IMAGE_SUFFIXES
            )
        elif path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
            discovered.append(path)
        else:
            raise BenchmarkInputError(f"not a supported local image: {path}")
    resolved = sorted({path.resolve() for path in discovered}, key=str)
    if not resolved:
        raise BenchmarkInputError("at least one local image is required")
    return resolved


def load_local_model(
    weights: str | Path,
    *,
    yolo_factory: Callable[[str], Any] | None = None,
) -> tuple[Any, Path]:
    """Load validated local weights, importing Ultralytics only when needed."""

    resolved = resolve_local_weights(weights)
    if yolo_factory is None:
        try:
            from ultralytics import YOLO  # type: ignore
        except ImportError as exc:  # pragma: no cover - host dependency
            raise RuntimeError(
                "ultralytics is not installed; install it on the benchmark host"
            ) from exc
        yolo_factory = YOLO
    return yolo_factory(str(resolved)), resolved


def benchmark_model(
    model: Any,
    images: Sequence[Path],
    *,
    weights: Path,
    runs_per_image: int = 10,
    warmup_runs: int = 1,
    device: str = "cpu",
    image_size: int = 640,
    confidence: float = 0.25,
    clock: Callable[[], float] = time.perf_counter,
) -> BenchmarkResult:
    """Measure synchronous model prediction latency for local image paths."""

    if not images:
        raise BenchmarkInputError("at least one image is required")
    if runs_per_image <= 0:
        raise BenchmarkInputError("runs_per_image must be greater than zero")
    if warmup_runs < 0:
        raise BenchmarkInputError("warmup_runs must not be negative")
    if image_size <= 0:
        raise BenchmarkInputError("image_size must be greater than zero")
    if not 0.0 <= confidence <= 1.0:
        raise BenchmarkInputError("confidence must be in [0, 1]")

    predict_options = {
        "device": device,
        "imgsz": image_size,
        "conf": confidence,
        "verbose": False,
        "save": False,
        "stream": False,
    }
    for index in range(warmup_runs):
        model.predict(source=str(images[index % len(images)]), **predict_options)

    latencies_seconds: list[float] = []
    for _ in range(runs_per_image):
        for image in images:
            started = clock()
            model.predict(source=str(image), **predict_options)
            elapsed = clock() - started
            if elapsed < 0:
                raise RuntimeError("benchmark clock moved backwards")
            latencies_seconds.append(elapsed)

    total_seconds = sum(latencies_seconds)
    latencies_ms = [value * 1000.0 for value in latencies_seconds]
    return BenchmarkResult(
        weights=str(weights.resolve()),
        images=[str(path.resolve()) for path in images],
        runs_per_image=runs_per_image,
        warmup_runs=warmup_runs,
        inferences=len(latencies_ms),
        latency_ms_p50=percentile(latencies_ms, 50.0),
        latency_ms_p95=percentile(latencies_ms, 95.0),
        latency_ms_mean=sum(latencies_ms) / len(latencies_ms),
        fps=len(latencies_seconds) / total_seconds if total_seconds else 0.0,
    )


def result_to_json(result: BenchmarkResult, *, compact: bool = False) -> str:
    return json.dumps(
        result.to_dict(),
        ensure_ascii=False,
        indent=None if compact else 2,
        sort_keys=True,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weights", required=True)
    parser.add_argument("--images", required=True, nargs="+")
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--confidence", type=float, default=0.25)
    parser.add_argument("--output", "--out", dest="output", type=Path, default=None)
    parser.add_argument("--compact", action="store_true")
    return parser


def _error_json(message: str) -> str:
    return json.dumps(
        {"schema": REPORT_SCHEMA, "ok": False, "error": message},
        ensure_ascii=False,
        sort_keys=True,
    )


def main(
    argv: list[str] | None = None,
    *,
    yolo_factory: Callable[[str], Any] | None = None,
    clock: Callable[[], float] = time.perf_counter,
) -> int:
    args = build_parser().parse_args(argv)
    try:
        weights = resolve_local_weights(args.weights)
        images = resolve_local_images(args.images)
        model, weights = load_local_model(weights, yolo_factory=yolo_factory)
        result = benchmark_model(
            model,
            images,
            weights=weights,
            runs_per_image=args.runs,
            warmup_runs=args.warmup,
            device=args.device,
            image_size=args.imgsz,
            confidence=args.confidence,
            clock=clock,
        )
    except (BenchmarkInputError, RuntimeError) as exc:
        print(_error_json(str(exc)), file=sys.stderr)
        return 2

    output = result_to_json(result, compact=args.compact) + "\n"
    if args.output is None:
        print(output, end="")
    else:
        args.output.write_text(output, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
