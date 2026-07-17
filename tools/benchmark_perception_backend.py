"""Benchmark offline de un backend de percepcion.

Mide latencia por frame (p50/p95/media), FPS efectivo y, si esta disponible,
memoria pico (tracemalloc). Por defecto usa el backend `mock` (sin pesos, sin
red). El reloj es inyectable para tests deterministas.

No instala paquetes ni descarga modelos ni usa red.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import tracemalloc
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from benchmark_yolo26_backend import percentile

REPO_ROOT = Path(__file__).resolve().parents[1]
_BRIDGE_SRC = REPO_ROOT / "ros2_ws" / "src" / "bridges" / "perception_bridge"
if str(_BRIDGE_SRC) not in sys.path:
    sys.path.insert(0, str(_BRIDGE_SRC))


@dataclass(frozen=True)
class BenchmarkResult:
    backend: str
    frames: int
    total_detections: int
    latency_ms_p50: float
    latency_ms_p95: float
    latency_ms_mean: float
    fps: float
    peak_memory_kb: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": "tfg.perception.benchmark.v1",
            "backend": self.backend,
            "frames": self.frames,
            "total_detections": self.total_detections,
            "latency_ms_p50": round(self.latency_ms_p50, 4),
            "latency_ms_p95": round(self.latency_ms_p95, 4),
            "latency_ms_mean": round(self.latency_ms_mean, 4),
            "fps": round(self.fps, 4),
            "peak_memory_kb": (
                None if self.peak_memory_kb is None else round(self.peak_memory_kb, 1)
            ),
        }


def benchmark_backend(
    backend: Any,
    *,
    frames: int = 50,
    image: Any = None,
    clock: Callable[[], float] | None = None,
    measure_memory: bool = True,
) -> BenchmarkResult:
    if frames <= 0:
        raise ValueError("frames debe ser > 0.")
    tick = clock or time.perf_counter
    latencies_ms: list[float] = []
    total_detections = 0

    started_memory = measure_memory and clock is None
    if started_memory:
        tracemalloc.start()

    for _ in range(frames):
        start = tick()
        detections = backend.detect(image)
        end = tick()
        elapsed = end - start
        if elapsed < 0:
            raise RuntimeError("benchmark clock moved backwards")
        latencies_ms.append(elapsed * 1000.0)
        total_detections += len(detections)

    peak_kb: float | None = None
    if started_memory:
        _current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        peak_kb = peak / 1024.0

    mean = sum(latencies_ms) / len(latencies_ms)
    total_s = sum(latencies_ms) / 1000.0
    fps = (frames / total_s) if total_s > 0 else 0.0
    return BenchmarkResult(
        backend=getattr(backend, "name", backend.__class__.__name__),
        frames=frames,
        total_detections=total_detections,
        latency_ms_p50=percentile(latencies_ms, 50.0),
        latency_ms_p95=percentile(latencies_ms, 95.0),
        latency_ms_mean=mean,
        fps=fps,
        peak_memory_kb=peak_kb,
    )


def result_to_markdown(result: BenchmarkResult) -> str:
    data = result.to_dict()
    return (
        f"# Benchmark percepcion: {data['backend']}\n\n"
        f"- Frames: {data['frames']}\n"
        f"- Detecciones totales: {data['total_detections']}\n"
        f"- Latencia p50: {data['latency_ms_p50']} ms\n"
        f"- Latencia p95: {data['latency_ms_p95']} ms\n"
        f"- Latencia media: {data['latency_ms_mean']} ms\n"
        f"- FPS: {data['fps']}\n"
        f"- Memoria pico: {data['peak_memory_kb']} kB\n"
    )


def _build_backend(name: str) -> Any:
    if name in ("mock", "fake"):
        from perception_bridge.backends.mock import MockDetectorBackend

        return MockDetectorBackend()
    raise ValueError(
        f"Backend '{name}' no disponible offline. Usa 'mock' para el benchmark sin pesos."
    )


def _error_json(message: str) -> str:
    return json.dumps(
        {"schema": "tfg.perception.benchmark.v1", "ok": False, "error": message},
        ensure_ascii=False,
        sort_keys=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", default="mock")
    parser.add_argument("--frames", type=int, default=50)
    parser.add_argument("--format", choices=("json", "md"), default="json")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    try:
        backend = _build_backend(args.backend)
        result = benchmark_backend(backend, frames=args.frames)
    except (ValueError, RuntimeError) as exc:
        print(_error_json(str(exc)), file=sys.stderr)
        return 2

    text = (
        json.dumps(result.to_dict(), ensure_ascii=False, indent=2, sort_keys=True)
        if args.format == "json"
        else result_to_markdown(result)
    )
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
