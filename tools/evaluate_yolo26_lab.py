"""Evaluate local YOLO26 laboratory weights without network side effects.

The JSON report includes detection quality, confusion matrix and separate CPU
and GPU latency sections. Unsupported devices are reported as unavailable;
their numbers are never fabricated.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterable

import yaml

from prepare_yolo26_lab_dataset import (
    CANONICAL_CLASSES,
    DatasetPreparationError,
    compute_prepared_dataset_hash,
    load_pipeline_config,
)

REPORT_SCHEMA = "tfg.yolo26.lab-evaluation.v1"
IMAGE_SUFFIXES = {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}


class EvaluationError(ValueError):
    """Raised when evaluation inputs are not local or contract-compatible."""


def _percentile(values: list[float], percent: float) -> float:
    if not values:
        raise EvaluationError("latency benchmark produced no samples")
    ordered = sorted(values)
    rank = (percent / 100.0) * (len(ordered) - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    fraction = rank - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def benchmark_model(
    model: Any,
    images: list[Path],
    *,
    weights: Path,
    runs_per_image: int,
    warmup_runs: int,
    device: str,
    image_size: int,
    confidence: float,
) -> dict[str, object]:
    """Measure local synchronous inference without model loading or downloads."""

    if not images or runs_per_image <= 0 or warmup_runs < 0:
        raise EvaluationError("invalid latency benchmark configuration")
    options = {
        "device": device,
        "imgsz": image_size,
        "conf": confidence,
        "verbose": False,
        "save": False,
        "stream": False,
    }
    for index in range(warmup_runs):
        model.predict(source=str(images[index % len(images)]), **options)
    samples: list[float] = []
    for _ in range(runs_per_image):
        for image in images:
            started = time.perf_counter()
            model.predict(source=str(image), **options)
            samples.append((time.perf_counter() - started) * 1000.0)
    total_ms = sum(samples)
    return {
        "weights": str(weights.resolve()),
        "inferences": len(samples),
        "latency_ms_p50": _percentile(samples, 50.0),
        "latency_ms_p95": _percentile(samples, 95.0),
        "latency_ms_mean": total_ms / len(samples),
        "fps": (len(samples) * 1000.0 / total_ms) if total_ms else 0.0,
    }


def _is_remote(value: str) -> bool:
    lowered = value.strip().lower()
    return "://" in lowered or lowered.startswith(("http:", "https:", "s3:", "gs:"))


def _local_file(value: Path, label: str) -> Path:
    if _is_remote(str(value)):
        raise EvaluationError(f"{label} must be a local file")
    resolved = value.expanduser().resolve()
    if not resolved.is_file():
        raise EvaluationError(f"{label} does not exist: {resolved}")
    return resolved


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _package_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "not-installed"


def _dataset_payload(dataset_yaml: Path) -> dict[str, Any]:
    try:
        payload = yaml.safe_load(dataset_yaml.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise EvaluationError(f"cannot parse dataset YAML: {exc}") from exc
    if not isinstance(payload, dict):
        raise EvaluationError("dataset YAML root must be a mapping")
    names = payload.get("names")
    if isinstance(names, dict):
        ordered = [names[key] for key in sorted(names, key=lambda item: int(item))]
    elif isinstance(names, list):
        ordered = names
    else:
        raise EvaluationError("dataset YAML names must be a list or mapping")
    if tuple(str(name) for name in ordered) != CANONICAL_CLASSES:
        raise EvaluationError(
            "dataset class order does not match the canonical TFG order"
        )
    return payload


def _prepared_dataset_manifest(dataset_yaml: Path) -> tuple[Path, dict[str, Any]]:
    manifest_path = dataset_yaml.parent / "dataset_manifest.json"
    if not manifest_path.is_file():
        raise EvaluationError("prepared dataset manifest is required")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise EvaluationError(f"cannot parse prepared dataset manifest: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("ok") is not True:
        raise EvaluationError("prepared dataset manifest must be successful")
    if tuple(manifest.get("classes") or ()) != CANONICAL_CLASSES:
        raise EvaluationError("prepared dataset manifest class order is not canonical")
    reported_yaml = manifest.get("dataset_yaml")
    if (
        not isinstance(reported_yaml, str)
        or Path(reported_yaml).expanduser().resolve() != dataset_yaml
    ):
        raise EvaluationError(
            "prepared dataset manifest references a different dataset YAML"
        )
    hashes = manifest.get("hashes")
    dataset_hash = hashes.get("dataset_sha256") if isinstance(hashes, dict) else None
    if not isinstance(dataset_hash, str) or len(dataset_hash) != 64:
        raise EvaluationError(
            "prepared dataset manifest must declare hashes.dataset_sha256"
        )
    return manifest_path, manifest


def _resolve_split_images(
    dataset_yaml: Path, payload: dict[str, Any], split: str
) -> list[Path]:
    root_raw = payload.get("path", ".")
    split_raw = payload.get(split)
    for label, raw in (("dataset path", root_raw), (f"split {split}", split_raw)):
        if not isinstance(raw, str) or not raw.strip() or _is_remote(raw):
            raise EvaluationError(f"{label} must be a non-empty local path")
    root_candidate = Path(root_raw).expanduser()
    root = (
        root_candidate
        if root_candidate.is_absolute()
        else dataset_yaml.parent / root_candidate
    ).resolve()
    split_candidate = Path(split_raw).expanduser()
    split_root = (
        split_candidate if split_candidate.is_absolute() else root / split_candidate
    ).resolve()
    if not split_root.is_dir():
        raise EvaluationError(
            f"evaluation image directory does not exist: {split_root}"
        )
    images = sorted(
        path.resolve()
        for path in split_root.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )
    if not images:
        raise EvaluationError(
            f"evaluation split contains no supported images: {split_root}"
        )
    return images


def build_evaluation_plan(
    config_path: Path,
    dataset_yaml: Path,
    weights: Path,
    *,
    devices: Iterable[str] | None = None,
    max_p95_ms: float = 250.0,
) -> dict[str, Any]:
    config_path = _local_file(config_path, "pipeline config")
    dataset_yaml = _local_file(dataset_yaml, "dataset YAML")
    weights = _local_file(weights, "weights")
    config = load_pipeline_config(config_path)
    dataset = _dataset_payload(dataset_yaml)
    dataset_manifest, manifest_payload = _prepared_dataset_manifest(dataset_yaml)
    evaluation = dict(config.get("evaluation", {}))
    split = str(evaluation.get("split", "test"))
    images = _resolve_split_images(dataset_yaml, dataset, split)
    selected_devices = [
        str(item) for item in (devices or evaluation.get("devices", []))
    ]
    if not selected_devices or any(not device.strip() for device in selected_devices):
        raise EvaluationError("evaluation devices must be non-empty")
    if len(set(selected_devices)) != len(selected_devices):
        raise EvaluationError("evaluation devices must not contain duplicates")
    if "cpu" not in selected_devices:
        raise EvaluationError("evaluation devices must include cpu")
    if not any(device != "cpu" for device in selected_devices):
        raise EvaluationError("evaluation devices must include a GPU candidate")
    if not math.isfinite(max_p95_ms) or max_p95_ms <= 0:
        raise EvaluationError("max p95 latency must be a positive finite number")
    return {
        "schema": REPORT_SCHEMA,
        "mode": "plan",
        "pipeline_version": str(config.get("pipeline_version", "unknown")),
        "classes": list(CANONICAL_CLASSES),
        "inputs": {
            "config": str(config_path),
            "dataset_yaml": str(dataset_yaml),
            "dataset_manifest": str(dataset_manifest),
            "weights": str(weights),
            "images": [str(path) for path in images],
        },
        "hashes": {
            "config_sha256": _sha256(config_path),
            "dataset_yaml_sha256": _sha256(dataset_yaml),
            "dataset_manifest_sha256": _sha256(dataset_manifest),
            "dataset_sha256": str(manifest_payload["hashes"]["dataset_sha256"]),
            "weights_sha256": _sha256(weights),
        },
        "versions": {
            "python": sys.version.split()[0],
            "ultralytics": _package_version("ultralytics"),
        },
        "validation": {
            "split": split,
            "device": "cpu",
            "imgsz": int(config["training"]["image_size"]),
            "conf": float(evaluation["confidence"]),
            "iou": float(evaluation["iou"]),
        },
        "benchmark": {
            "devices": selected_devices,
            "runs": int(evaluation["benchmark_runs"]),
            "warmup": int(evaluation["benchmark_warmup"]),
            "max_p95_ms": float(max_p95_ms),
        },
        "person_data_governance": config["governance"]["person"],
        "reproduce": {
            "command": [
                sys.executable,
                str(Path(__file__).resolve()),
                "--config",
                str(config_path),
                "--dataset-yaml",
                str(dataset_yaml),
                "--weights",
                str(weights),
                "--devices",
                *selected_devices,
                "--max-p95-ms",
                str(max_p95_ms),
            ]
        },
    }


def _verify_plan_binding(plan: dict[str, Any]) -> None:
    inputs = plan.get("inputs")
    hashes = plan.get("hashes")
    if not isinstance(inputs, dict) or not isinstance(hashes, dict):
        raise EvaluationError("evaluation plan is missing input provenance")
    paths: dict[str, Path] = {}
    for name in ("config", "dataset_yaml", "dataset_manifest", "weights"):
        raw_path = inputs.get(name)
        expected_hash = hashes.get(f"{name}_sha256")
        if (
            not isinstance(raw_path, str)
            or not raw_path
            or not isinstance(expected_hash, str)
        ):
            raise EvaluationError(f"evaluation plan is missing {name} provenance")
        paths[name] = _local_file(Path(raw_path), name.replace("_", " "))
        if _sha256(paths[name]) != expected_hash:
            raise EvaluationError(
                f"evaluation {name} changed after the plan was created"
            )
    manifest_path, manifest = _prepared_dataset_manifest(paths["dataset_yaml"])
    if manifest_path != paths["dataset_manifest"]:
        raise EvaluationError("evaluation dataset manifest path is not canonical")
    if manifest.get("hashes", {}).get("dataset_sha256") != hashes.get("dataset_sha256"):
        raise EvaluationError(
            "evaluation prepared dataset hash changed after the plan was created"
        )
    if compute_prepared_dataset_hash(paths["dataset_yaml"].parent) != hashes.get(
        "dataset_sha256"
    ):
        raise EvaluationError(
            "evaluation prepared dataset content changed after the plan was created"
        )


def _as_float(value: object, label: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise EvaluationError(f"validation result does not expose {label}") from exc


def _matrix_to_list(value: object) -> list[list[float]]:
    if hasattr(value, "tolist"):
        value = value.tolist()
    if not isinstance(value, (list, tuple)):
        raise EvaluationError("validation result does not expose a confusion matrix")
    matrix: list[list[float]] = []
    for row in value:
        if hasattr(row, "tolist"):
            row = row.tolist()
        if not isinstance(row, (list, tuple)):
            raise EvaluationError("confusion matrix rows must be sequences")
        matrix.append([float(item) for item in row])
    return matrix


def _extract_quality(metrics: Any) -> dict[str, Any]:
    box = getattr(metrics, "box", None)
    confusion = getattr(getattr(metrics, "confusion_matrix", None), "matrix", None)
    return {
        "map50_95": _as_float(getattr(box, "map", None), "mAP50-95"),
        "map50": _as_float(getattr(box, "map50", None), "mAP50"),
        "precision": _as_float(getattr(box, "mp", None), "precision"),
        "recall": _as_float(getattr(box, "mr", None), "recall"),
        "confusion_matrix": _matrix_to_list(confusion),
        "confusion_matrix_labels": [*CANONICAL_CLASSES, "background"],
    }


def evaluate_model(
    plan: dict[str, Any],
    *,
    model_factory: Callable[[str], Any] | None = None,
    benchmark_runner: Callable[..., Any] = benchmark_model,
) -> dict[str, Any]:
    _verify_plan_binding(plan)
    if model_factory is None:
        try:
            from ultralytics import YOLO  # type: ignore
        except ImportError as exc:  # pragma: no cover - host dependency
            raise EvaluationError(
                "ultralytics is not installed; install a pinned version explicitly"
            ) from exc
        model_factory = YOLO
    model = model_factory(plan["inputs"]["weights"])
    validation = plan["validation"]
    metrics = model.val(
        data=plan["inputs"]["dataset_yaml"],
        split=validation["split"],
        device=validation["device"],
        imgsz=validation["imgsz"],
        conf=validation["conf"],
        iou=validation["iou"],
        plots=False,
        save_json=False,
        verbose=False,
    )
    images = [Path(path) for path in plan["inputs"]["images"]]
    latency: dict[str, dict[str, Any]] = {}
    for device in plan["benchmark"]["devices"]:
        label = "cpu" if device == "cpu" else "gpu"
        try:
            result = benchmark_runner(
                model,
                images,
                weights=Path(plan["inputs"]["weights"]),
                runs_per_image=plan["benchmark"]["runs"],
                warmup_runs=plan["benchmark"]["warmup"],
                device=device,
                image_size=validation["imgsz"],
                confidence=validation["conf"],
            )
            rendered = result.to_dict() if hasattr(result, "to_dict") else dict(result)
            p95_ms = float(rendered["latency_ms_p95"])
            if not math.isfinite(p95_ms) or p95_ms <= 0:
                raise EvaluationError(
                    f"{label} benchmark returned an invalid p95 latency"
                )
            latency[label] = {
                "status": "measured",
                "device": device,
                **rendered,
                "max_p95_ms": float(plan["benchmark"]["max_p95_ms"]),
                "within_budget": p95_ms <= float(plan["benchmark"]["max_p95_ms"]),
            }
        except Exception as exc:  # device/backend availability is host-dependent
            latency[label] = {
                "status": "unavailable",
                "device": device,
                "error": f"{type(exc).__name__}: {exc}",
            }
    return {
        **plan,
        "mode": "completed",
        "ok": True,
        "quality": _extract_quality(metrics),
        "latency": latency,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--dataset-yaml", required=True, type=Path)
    parser.add_argument("--weights", required=True, type=Path)
    parser.add_argument("--devices", nargs="+", default=None)
    parser.add_argument("--max-p95-ms", type=float, default=250.0)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--report", type=Path, default=None)
    return parser


def main(
    argv: list[str] | None = None,
    *,
    model_factory: Callable[[str], Any] | None = None,
    benchmark_runner: Callable[..., Any] = benchmark_model,
) -> int:
    args = build_parser().parse_args(argv)
    try:
        plan = build_evaluation_plan(
            args.config,
            args.dataset_yaml,
            args.weights,
            devices=args.devices,
            max_p95_ms=args.max_p95_ms,
        )
        report = (
            plan
            if args.dry_run
            else evaluate_model(
                plan,
                model_factory=model_factory,
                benchmark_runner=benchmark_runner,
            )
        )
    except (DatasetPreparationError, EvaluationError, OSError) as exc:
        print(
            json.dumps({"schema": REPORT_SCHEMA, "ok": False, "error": str(exc)}),
            file=sys.stderr,
        )
        return 2
    rendered = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    if args.report is None:
        print(rendered, end="")
    else:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(rendered, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
