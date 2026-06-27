"""Tests del benchmark offline de backends de percepcion. Sin red ni pesos."""

from __future__ import annotations

import json

import pytest

from benchmark_perception_backend import (
    BenchmarkResult,
    benchmark_backend,
    main,
    percentile,
)
from perception_bridge.backends.mock import MockDetectorBackend


class _FixedLatencyClock:
    """Reloj inyectable: avanza `step` segundos en cada llamada."""

    def __init__(self, step: float) -> None:
        self.now = 0.0
        self.step = step

    def __call__(self) -> float:
        value = self.now
        self.now += self.step
        return value


def test_percentile_interpolates() -> None:
    values = [10.0, 20.0, 30.0, 40.0]
    assert percentile(values, 0) == 10.0
    assert percentile(values, 100) == 40.0
    assert percentile(values, 50) == 25.0
    with pytest.raises(ValueError):
        percentile([], 50)
    assert percentile([7.0], 95) == 7.0


def test_benchmark_is_deterministic_with_injected_clock() -> None:
    # 2 ticks por frame (inicio/fin). step=0.005 => 5 ms por frame.
    clock = _FixedLatencyClock(step=0.005)
    result = benchmark_backend(
        MockDetectorBackend(), frames=4, clock=clock, measure_memory=False
    )
    assert isinstance(result, BenchmarkResult)
    assert result.frames == 4
    # Latencias constantes (5 ms): p50/p95/media coinciden (rounded en to_dict).
    data = result.to_dict()
    assert data["latency_ms_p50"] == 5.0
    assert data["latency_ms_p95"] == 5.0
    assert data["latency_ms_mean"] == 5.0
    # 4 frames * 5 ms = 20 ms => 200 FPS.
    assert abs(result.fps - 200.0) < 1e-6
    # Con reloj inyectado no se mide memoria.
    assert result.peak_memory_kb is None


def test_benchmark_counts_detections_and_runs_with_real_clock() -> None:
    result = benchmark_backend(MockDetectorBackend(), frames=6)
    assert result.frames == 6
    # El guion mock alterna 3 y 2 detecciones por frame.
    assert result.total_detections > 0
    assert result.fps > 0.0
    assert result.peak_memory_kb is None or result.peak_memory_kb >= 0.0


def test_benchmark_result_schema_is_stable() -> None:
    result = benchmark_backend(
        MockDetectorBackend(),
        frames=3,
        clock=_FixedLatencyClock(0.002),
        measure_memory=False,
    )
    data = result.to_dict()
    assert data["schema"] == "tfg.perception.benchmark.v1"
    for key in (
        "backend",
        "frames",
        "total_detections",
        "latency_ms_p50",
        "latency_ms_p95",
        "latency_ms_mean",
        "fps",
        "peak_memory_kb",
    ):
        assert key in data, key
    # Serializable de forma estable.
    assert json.loads(json.dumps(data, sort_keys=True))["backend"] == "mock"


def test_main_runs_with_mock_backend(capsys) -> None:
    assert main(["--backend", "mock", "--frames", "3", "--format", "json"]) == 0
    out = capsys.readouterr().out
    assert "tfg.perception.benchmark.v1" in out


def test_benchmark_rejects_zero_frames() -> None:
    with pytest.raises(ValueError):
        benchmark_backend(MockDetectorBackend(), frames=0)


def test_main_rejects_zero_frames_without_traceback(capsys) -> None:
    assert main(["--backend", "mock", "--frames", "0", "--format", "json"]) == 2
    err = json.loads(capsys.readouterr().err)
    assert err["ok"] is False
    assert err["schema"] == "tfg.perception.benchmark.v1"
