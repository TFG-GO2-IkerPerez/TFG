"""Train YOLO26 from local weights and a prepared local laboratory dataset.

No model identifier or URL is accepted. ``--dry-run`` validates inputs and
emits the exact deterministic training plan without importing Ultralytics.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import sys
from pathlib import Path
from typing import Any, Callable

import yaml

from prepare_yolo26_lab_dataset import (
    CANONICAL_CLASSES,
    DatasetPreparationError,
    compute_prepared_dataset_hash,
    load_pipeline_config,
)

REPORT_SCHEMA = "tfg.yolo26.lab-training.v1"


class TrainingError(ValueError):
    """Raised when a training request is not local or reproducible."""


def _is_remote(value: str) -> bool:
    lowered = value.strip().lower()
    return "://" in lowered or lowered.startswith(("http:", "https:", "s3:", "gs:"))


def _local_file(value: Path, label: str) -> Path:
    if _is_remote(str(value)):
        raise TrainingError(f"{label} must be a local file")
    resolved = value.expanduser().resolve()
    if not resolved.is_file():
        raise TrainingError(f"{label} does not exist: {resolved}")
    return resolved


def _local_directory(value: Path, label: str) -> Path:
    if _is_remote(str(value)):
        raise TrainingError(f"{label} must be a local directory")
    return value.expanduser().resolve()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _dataset_contract(dataset_yaml: Path) -> tuple[str, str]:
    try:
        payload = yaml.safe_load(dataset_yaml.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise TrainingError(f"cannot parse dataset YAML: {exc}") from exc
    if not isinstance(payload, dict):
        raise TrainingError("dataset YAML root must be a mapping")
    names = payload.get("names")
    if isinstance(names, dict):
        ordered = [names[key] for key in sorted(names, key=lambda item: int(item))]
    elif isinstance(names, list):
        ordered = names
    else:
        raise TrainingError("dataset YAML names must be a list or mapping")
    if tuple(str(name) for name in ordered) != CANONICAL_CLASSES:
        raise TrainingError(
            "dataset class order does not match the canonical TFG order"
        )
    root_raw = payload.get("path", ".")
    if not isinstance(root_raw, str) or _is_remote(root_raw):
        raise TrainingError("dataset path must be local")
    root_path = Path(root_raw).expanduser()
    root = (
        root_path if root_path.is_absolute() else dataset_yaml.parent / root_path
    ).resolve()
    for split in ("train", "val", "test"):
        split_raw = payload.get(split)
        if not isinstance(split_raw, str) or not split_raw or _is_remote(split_raw):
            raise TrainingError(f"dataset split {split} must be a local path")
        split_path = Path(split_raw).expanduser()
        resolved_split = (
            split_path if split_path.is_absolute() else root / split_path
        ).resolve()
        if not resolved_split.is_dir():
            raise TrainingError(
                f"dataset split {split} does not exist: {resolved_split}"
            )
    manifest = dataset_yaml.parent / "dataset_manifest.json"
    if not manifest.is_file():
        raise TrainingError("prepared dataset manifest is required")
    try:
        manifest_payload = json.loads(manifest.read_text(encoding="utf-8"))
        declared_hash = str(manifest_payload["hashes"]["dataset_sha256"])
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise TrainingError(f"invalid dataset manifest: {exc}") from exc
    actual_hash = compute_prepared_dataset_hash(dataset_yaml.parent)
    if actual_hash != declared_hash:
        raise TrainingError(
            "prepared dataset content does not match dataset_manifest.json"
        )
    return actual_hash, _sha256(manifest)


def _package_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "not-installed"


def build_training_plan(
    config_path: Path,
    dataset_yaml: Path,
    weights: Path,
    output_root: Path,
    *,
    device: str = "cpu",
    run_name: str | None = None,
    overrides: dict[str, int] | None = None,
) -> dict[str, Any]:
    config_path = _local_file(config_path, "pipeline config")
    dataset_yaml = _local_file(dataset_yaml, "dataset YAML")
    weights = _local_file(weights, "weights")
    output_root = _local_directory(output_root, "output root")
    config = load_pipeline_config(config_path)
    dataset_hash, manifest_hash = _dataset_contract(dataset_yaml)
    training = dict(config.get("training", {}))
    for key, value in (overrides or {}).items():
        if value is not None:
            training[key] = value
    seed = int(config["seed"])
    effective_name = run_name or f"yolo26-lab-s{seed}-{dataset_hash[:10]}"
    if not effective_name or any(char in effective_name for char in "/\\"):
        raise TrainingError("run name must be a single local path component")
    run_directory = output_root / effective_name
    if run_directory.exists():
        raise TrainingError(f"training run already exists: {run_directory}")
    options = {
        "data": str(dataset_yaml),
        "project": str(output_root),
        "name": effective_name,
        "device": str(device),
        "imgsz": int(training["image_size"]),
        "epochs": int(training["epochs"]),
        "batch": int(training["batch"]),
        "workers": int(training["workers"]),
        "patience": int(training["patience"]),
        "seed": seed,
        "deterministic": bool(training.get("deterministic", True)),
        "exist_ok": False,
        "resume": False,
        "pretrained": False,
        "amp": False,
        "plots": False,
        "verbose": True,
    }
    if min(options["imgsz"], options["epochs"], options["batch"]) <= 0:
        raise TrainingError("image_size, epochs and batch must be greater than zero")
    if options["workers"] < 0 or options["patience"] < 0:
        raise TrainingError("workers and patience must not be negative")
    return {
        "schema": REPORT_SCHEMA,
        "mode": "plan",
        "pipeline_version": str(config.get("pipeline_version", "unknown")),
        "model_family": str(training.get("model_family", "yolo26")),
        "classes": list(CANONICAL_CLASSES),
        "inputs": {
            "config": str(config_path),
            "dataset_yaml": str(dataset_yaml),
            "weights": str(weights),
        },
        "hashes": {
            "config_sha256": _sha256(config_path),
            "dataset_sha256": dataset_hash,
            "dataset_manifest_sha256": manifest_hash,
            "weights_sha256": _sha256(weights),
        },
        "versions": {
            "python": sys.version.split()[0],
            "ultralytics": _package_version("ultralytics"),
        },
        "options": options,
        "run_directory": str(run_directory),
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
                "--output",
                str(output_root),
                "--device",
                str(device),
                "--run-name",
                effective_name,
            ]
        },
    }


def execute_training(
    plan: dict[str, Any],
    *,
    model_factory: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    if model_factory is None:
        try:
            from ultralytics import YOLO  # type: ignore
        except ImportError as exc:  # pragma: no cover - host dependency
            raise TrainingError(
                "ultralytics is not installed; install a pinned version explicitly"
            ) from exc
        model_factory = YOLO
    model = model_factory(plan["inputs"]["weights"])
    result = model.train(**plan["options"])
    save_dir = Path(getattr(result, "save_dir", plan["run_directory"])).resolve()
    weights_directory = save_dir / "weights"
    artifacts: dict[str, dict[str, object]] = {}
    for name in ("best.pt", "last.pt"):
        candidate = weights_directory / name
        if not candidate.is_file() or candidate.stat().st_size <= 0:
            raise TrainingError(f"training did not produce a non-empty {name} artifact")
        artifacts[name.removesuffix(".pt")] = {
            "path": str(candidate),
            "sha256": _sha256(candidate),
            "bytes": candidate.stat().st_size,
        }
    return {
        **plan,
        "mode": "completed",
        "ok": True,
        "run_directory": str(save_dir),
        "artifacts": artifacts,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--dataset-yaml", required=True, type=Path)
    parser.add_argument("--weights", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--run-name", default=None)
    parser.add_argument("--epochs", type=int, default=None)
    parser.add_argument("--batch", type=int, default=None)
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--report", type=Path, default=None)
    return parser


def main(
    argv: list[str] | None = None,
    *,
    model_factory: Callable[[str], Any] | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    try:
        plan = build_training_plan(
            args.config,
            args.dataset_yaml,
            args.weights,
            args.output,
            device=args.device,
            run_name=args.run_name,
            overrides={
                "epochs": args.epochs,
                "batch": args.batch,
                "workers": args.workers,
            },
        )
        report = (
            plan
            if args.dry_run
            else execute_training(plan, model_factory=model_factory)
        )
    except (DatasetPreparationError, TrainingError, OSError) as exc:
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
