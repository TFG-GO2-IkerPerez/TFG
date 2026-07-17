"""Focused tests for the offline YOLO26 audit and benchmark tools."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from audit_yolo26_dataset import audit_dataset, main as audit_main
from benchmark_yolo26_backend import (
    BenchmarkInputError,
    benchmark_model,
    main as benchmark_main,
    resolve_local_images,
)


def _write_dataset(root: Path) -> None:
    (root / "data.yaml").write_text(
        "path: .\n"
        "train: images/train\n"
        "val: images/val\n"
        "test: images/test\n"
        "nc: 2\n"
        "names: [ball, bottle]\n",
        encoding="utf-8",
    )
    for index, split in enumerate(("train", "val", "test")):
        (root / "images" / split).mkdir(parents=True)
        (root / "labels" / split).mkdir(parents=True)
        (root / "images" / split / f"sample-{index}.jpg").write_bytes(
            f"image-{split}".encode("ascii")
        )
        (root / "labels" / split / f"sample-{index}.txt").write_text(
            f"{index % 2} 0.5 0.5 0.25 0.25\n", encoding="utf-8"
        )


def test_dataset_audit_accepts_complete_normalized_dataset(tmp_path: Path) -> None:
    _write_dataset(tmp_path)

    report = audit_dataset(tmp_path)
    payload = report.to_dict()

    assert report.ok is True
    assert payload["schema"] == "tfg.yolo26.dataset-audit.v1"
    assert payload["classes"] == ["ball", "bottle"]
    assert payload["totals"] == {"images": 3, "labels": 3, "annotations": 3}
    assert set(payload["splits"]) == {"train", "val", "test"}
    assert payload["class_balance"][0]["count"] == 2
    assert payload["class_balance"][1]["count"] == 1
    assert payload["duplicate_images"] == []
    assert payload["split_leakage"] == []


def test_dataset_audit_rejects_bad_labels_and_orphans(tmp_path: Path) -> None:
    _write_dataset(tmp_path)
    (tmp_path / "labels" / "train" / "sample-0.txt").write_text(
        "0 1.1 0.5 0.2 0.2\n" "7 0.5 0.5 0.2 0.2\n" "not-a-label\n",
        encoding="utf-8",
    )
    (tmp_path / "images" / "val" / "unlabeled.png").write_bytes(b"image")
    (tmp_path / "labels" / "test" / "ghost.txt").write_text(
        "0 0.5 0.5 0.1 0.1\n", encoding="utf-8"
    )

    report = audit_dataset(tmp_path)

    assert report.ok is False
    assert len(report.invalid_labels) == 3
    assert report.orphan_images == ["images/val/unlabeled.png"]
    assert report.orphan_labels == ["labels/test/ghost.txt"]
    assert any("normalized" in item["reason"] for item in report.invalid_labels)


def test_dataset_audit_requires_all_splits_and_valid_yaml(tmp_path: Path) -> None:
    _write_dataset(tmp_path)
    (tmp_path / "labels" / "test" / "sample-2.txt").unlink()
    (tmp_path / "labels" / "test").rmdir()
    (tmp_path / "data.yaml").write_text(
        "train: images/train\nval: images/val\ntest: images/other\nnames: {1: ball}\n",
        encoding="utf-8",
    )

    report = audit_dataset(tmp_path)

    assert report.ok is False
    assert any("missing directory: labels/test" in error for error in report.errors)
    assert any("contiguous" in error for error in report.errors)
    assert any("images/test" in error for error in report.errors)


def test_dataset_audit_cli_writes_json_and_exit_status(tmp_path: Path) -> None:
    _write_dataset(tmp_path)
    output = tmp_path / "audit.json"

    assert (
        audit_main(["--dataset", str(tmp_path), "--output", str(output), "--compact"])
        == 0
    )
    assert json.loads(output.read_text(encoding="utf-8"))["ok"] is True


class _FakeModel:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []

    def predict(self, *, source: str, **options: object) -> list[object]:
        self.calls.append((source, options))
        return []


def test_benchmark_calculates_percentiles_and_fps(tmp_path: Path) -> None:
    weights = tmp_path / "yolo26n.pt"
    image_a = tmp_path / "a.jpg"
    image_b = tmp_path / "b.png"
    weights.write_bytes(b"local-weights")
    image_a.write_bytes(b"image-a")
    image_b.write_bytes(b"image-b")
    ticks = iter((0.0, 0.01, 1.0, 1.02))
    model = _FakeModel()

    result = benchmark_model(
        model,
        [image_a, image_b],
        weights=weights,
        runs_per_image=1,
        warmup_runs=0,
        clock=lambda: next(ticks),
    )

    assert result.inferences == 2
    assert result.latency_ms_p50 == pytest.approx(15.0)
    assert result.latency_ms_p95 == pytest.approx(19.5)
    assert result.fps == pytest.approx(2 / 0.03)
    assert all(Path(source).is_absolute() for source, _ in model.calls)


def test_benchmark_rejects_remote_and_missing_inputs_before_loading(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(BenchmarkInputError):
        resolve_local_images(["https://example.invalid/image.jpg"])

    loaded = False

    def forbidden_factory(_weights: str) -> object:
        nonlocal loaded
        loaded = True
        raise AssertionError("model loading must happen after path validation")

    exit_code = benchmark_main(
        [
            "--weights",
            str(tmp_path / "missing.pt"),
            "--images",
            str(tmp_path / "missing.jpg"),
        ],
        yolo_factory=forbidden_factory,
    )

    assert exit_code == 2
    assert loaded is False
    assert json.loads(capsys.readouterr().err)["ok"] is False


def test_benchmark_cli_uses_only_resolved_local_paths(tmp_path: Path) -> None:
    weights = tmp_path / "yolo26n.pt"
    image = tmp_path / "frame.jpg"
    output = tmp_path / "benchmark.json"
    weights.write_bytes(b"local-weights")
    image.write_bytes(b"local-image")
    model = _FakeModel()
    loaded_weights: list[str] = []

    def factory(path: str) -> _FakeModel:
        loaded_weights.append(path)
        return model

    ticks = iter((0.0, 0.005))
    exit_code = benchmark_main(
        [
            "--weights",
            str(weights),
            "--images",
            str(image),
            "--runs",
            "1",
            "--warmup",
            "0",
            "--output",
            str(output),
        ],
        yolo_factory=factory,
        clock=lambda: next(ticks),
    )

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert exit_code == 0
    assert loaded_weights == [str(weights.resolve())]
    assert payload["inferences"] == 1
    assert payload["latency_ms_p50"] == 5.0
    assert payload["fps"] == 200.0
    source, options = model.calls[0]
    assert source == str(image.resolve())
    assert options["save"] is False
    assert options["stream"] is False
