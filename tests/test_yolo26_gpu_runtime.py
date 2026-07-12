from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

import verify_yolo26_gpu_runtime as verifier


class _FakeCuda:
    def __init__(self, *, free_mib: int = 6144) -> None:
        self.free_mib = free_mib

    def is_available(self) -> bool:
        return True

    def device_count(self) -> int:
        return 1

    def mem_get_info(self, _device: int) -> tuple[int, int]:
        mib = 1024 * 1024
        return self.free_mib * mib, 8192 * mib

    def reset_peak_memory_stats(self, _device: int) -> None:
        return None

    def synchronize(self, _device: int) -> None:
        return None

    def max_memory_allocated(self, _device: int) -> int:
        return 384 * 1024 * 1024

    def max_memory_reserved(self, _device: int) -> int:
        return 512 * 1024 * 1024

    def get_device_name(self, _device: int) -> str:
        return "Fake RTX"


class _FakeTorch:
    __version__ = "2.13.0"
    version = SimpleNamespace(cuda="13.0")

    def __init__(self, *, free_mib: int = 6144) -> None:
        self.cuda = _FakeCuda(free_mib=free_mib)


class _FakeModel:
    def __init__(self, weights: str) -> None:
        self.weights = weights
        self.calls: list[dict[str, object]] = []

    def predict(self, **kwargs: object) -> list[SimpleNamespace]:
        self.calls.append(kwargs)
        return [SimpleNamespace(boxes=[], orig_shape=(64, 64))]


def test_gpu_probe_measures_real_cuda_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    weights = tmp_path / "yolo26n.pt"
    weights.write_bytes(b"pinned-yolo26")
    model = _FakeModel(str(weights))
    ticks = iter((0.0, 0.010, 0.020, 0.035))
    monkeypatch.setattr(verifier.importlib.metadata, "version", lambda _name: "8.4.92")

    report = verifier.verify_gpu_runtime(
        weights=weights,
        image_size=64,
        warmup_runs=1,
        measured_runs=2,
        max_p95_ms=100.0,
        min_free_vram_mib=1024,
        model_factory=lambda _weights: model,
        image_factory=lambda size: (size, size, 3),
        torch_module=_FakeTorch(),
        clock=lambda: next(ticks),
    )

    assert report["ok"] is True
    assert report["scope"] == "cuda_runtime_baseline_not_dataset_acceptance"
    assert report["execution"]["device"] == "cuda:0"
    assert report["execution"]["latency_ms_p95"] == pytest.approx(14.75)
    assert report["gpu"]["peak_reserved_mib"] == 512
    assert len(model.calls) == 3
    assert all(call["device"] == 0 for call in model.calls)


def test_gpu_probe_enforces_free_vram_margin(tmp_path: Path) -> None:
    weights = tmp_path / "yolo26n.pt"
    weights.write_bytes(b"pinned-yolo26")

    with pytest.raises(verifier.GpuVerificationError, match="VRAM free"):
        verifier.verify_gpu_runtime(
            weights=weights,
            image_size=64,
            warmup_runs=1,
            measured_runs=1,
            max_p95_ms=100.0,
            min_free_vram_mib=1024,
            model_factory=_FakeModel,
            image_factory=lambda size: (size, size, 3),
            torch_module=_FakeTorch(free_mib=768),
        )


def test_gpu_probe_rejects_latency_regression(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    weights = tmp_path / "yolo26n.pt"
    weights.write_bytes(b"pinned-yolo26")
    ticks = iter((0.0, 0.500))
    monkeypatch.setattr(verifier.importlib.metadata, "version", lambda _name: "8.4.92")

    with pytest.raises(verifier.GpuVerificationError, match="exceeds"):
        verifier.verify_gpu_runtime(
            weights=weights,
            image_size=64,
            warmup_runs=1,
            measured_runs=1,
            max_p95_ms=250.0,
            min_free_vram_mib=1024,
            model_factory=_FakeModel,
            image_factory=lambda size: (size, size, 3),
            torch_module=_FakeTorch(),
            clock=lambda: next(ticks),
        )
