"""Export and verify an accepted YOLO26 laboratory deployment bundle.

The tool only accepts local files.  Export is allowed after the evaluation and
per-class acceptance reports prove that the exact input weights were approved.
Ultralytics is imported lazily and automatic dependency installation is disabled.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

import yaml

from prepare_yolo26_lab_dataset import CANONICAL_CLASSES
from yolo26_acceptance_gate import (
    AcceptanceError,
    VerifiedEvaluation,
    acceptance_from_evaluation_report,
    load_verified_evaluation,
)

REPORT_SCHEMA = "tfg.yolo26.lab-export.v1"
MANIFEST_SCHEMA = "tfg.yolo26.deployment-manifest.v1"
SUPPORTED_FORMATS = ("onnx", "engine")
ARTIFACT_FORMAT_BY_SUFFIX = {
    ".pt": "pytorch",
    ".onnx": "onnx",
    ".engine": "engine",
}
ARTIFACT_SUFFIX_BY_FORMAT = {
    value: key for key, value in ARTIFACT_FORMAT_BY_SUFFIX.items()
}


class DeploymentError(ValueError):
    """Raised when a deployment cannot be proven local and accepted."""


def _is_remote(value: str) -> bool:
    lowered = value.strip().lower()
    return "://" in lowered or lowered.startswith(("http:", "https:", "s3:", "gs:"))


def _local_file(path: Path, label: str) -> Path:
    if _is_remote(str(path)):
        raise DeploymentError(f"{label} must be a local file")
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise DeploymentError(f"{label} does not exist: {resolved}")
    return resolved


def _empty_output(path: Path) -> Path:
    if _is_remote(str(path)):
        raise DeploymentError("output must be a local directory")
    resolved = path.expanduser().resolve()
    if resolved.exists() and any(resolved.iterdir()):
        raise DeploymentError(f"output directory must be empty: {resolved}")
    return resolved


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: Path, label: str) -> tuple[Path, dict[str, Any], str]:
    resolved = _local_file(path, label)
    try:
        content = resolved.read_bytes()
        payload = json.loads(content.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise DeploymentError(f"cannot parse {label}: {exc}") from exc
    if not isinstance(payload, dict):
        raise DeploymentError(f"{label} must contain a JSON object")
    return resolved, payload, hashlib.sha256(content).hexdigest()


def _is_sha256(value: object) -> bool:
    return bool(
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _validate_acceptance(payload: dict[str, Any], evidence: VerifiedEvaluation) -> str:
    if payload.get("schema") != "tfg.yolo26.lab-acceptance.v1":
        raise DeploymentError("unexpected acceptance report schema")
    source = payload.get("source")
    if not isinstance(source, dict):
        raise DeploymentError("acceptance report is unbound to evaluation evidence")
    predicted_axis = source.get("predicted_axis")
    if predicted_axis not in {"rows", "cols"}:
        raise DeploymentError("acceptance report has an invalid predicted axis")
    expected_source = evidence.source_binding(predicted_axis=str(predicted_axis))
    if source != expected_source:
        raise DeploymentError(
            "acceptance report binding is stale or does not match inputs"
        )
    expected = acceptance_from_evaluation_report(
        evidence.evaluation,
        evidence.config,
        predicted_axis=str(predicted_axis),
    )
    verdict_fields = (
        "accepted",
        "required_classes",
        "failing_required_classes",
        "disable_classes",
        "per_class",
    )
    if any(payload.get(field) != expected.get(field) for field in verdict_fields):
        raise DeploymentError("acceptance verdict does not match evaluation and config")
    if payload.get("accepted") is not True:
        raise DeploymentError("per-class acceptance gate did not pass")
    if tuple(payload.get("required_classes") or ()) != CANONICAL_CLASSES:
        raise DeploymentError(
            "acceptance report does not require every canonical class"
        )
    if payload.get("failing_required_classes") or payload.get("disable_classes"):
        raise DeploymentError("accepted deployment cannot contain disabled classes")
    return str(predicted_axis)


def _selected_formats(
    config: dict[str, Any], requested: Iterable[str] | None
) -> tuple[str, ...]:
    deployment = config.get("deployment")
    export = deployment.get("export") if isinstance(deployment, dict) else None
    configured = export.get("formats") if isinstance(export, dict) else None
    formats = tuple(str(item) for item in (requested or configured or ("onnx",)))
    if not formats or len(set(formats)) != len(formats):
        raise DeploymentError("export formats must be unique and non-empty")
    unsupported = sorted(set(formats) - set(SUPPORTED_FORMATS))
    if unsupported:
        raise DeploymentError("unsupported export formats: " + ", ".join(unsupported))
    return formats


def build_export_plan(
    config_path: Path,
    weights: Path,
    evaluation_report: Path,
    acceptance_report: Path,
    output: Path,
    *,
    formats: Iterable[str] | None = None,
    device: str | None = None,
) -> dict[str, Any]:
    config_path = _local_file(config_path, "pipeline config")
    weights = _local_file(weights, "weights")
    evaluation_path = _local_file(evaluation_report, "evaluation report")
    acceptance_path, acceptance, acceptance_hash = _load_json(
        acceptance_report, "acceptance report"
    )
    output = _empty_output(output)
    weights_hash = _sha256(weights)
    try:
        evidence = load_verified_evaluation(config_path, evaluation_path)
    except AcceptanceError as exc:
        raise DeploymentError(str(exc)) from exc
    if evidence.hashes["weights_sha256"] != weights_hash:
        raise DeploymentError("evaluation report does not match the input weights")
    predicted_axis = _validate_acceptance(acceptance, evidence)
    config = evidence.config

    deployment = config.get("deployment", {})
    export_config = deployment.get("export", {}) if isinstance(deployment, dict) else {}
    selected_formats = _selected_formats(config, formats)
    image_size = int(config["training"]["image_size"])
    if image_size <= 0:
        raise DeploymentError("image size must be greater than zero")
    selected_device = str(device or export_config.get("device", "cpu"))
    options: dict[str, dict[str, Any]] = {}
    for export_format in selected_formats:
        common = {
            "format": export_format,
            "imgsz": image_size,
            "device": selected_device,
            "dynamic": bool(export_config.get("dynamic", False)),
            "simplify": bool(export_config.get("simplify", False)),
            "half": bool(export_config.get("half", False)),
        }
        if export_format == "onnx":
            common["opset"] = int(export_config.get("opset", 17))
        options[export_format] = common

    return {
        "schema": REPORT_SCHEMA,
        "mode": "plan",
        "accepted": True,
        "classes": list(CANONICAL_CLASSES),
        "inputs": {
            "config": str(config_path),
            "weights": str(weights),
            "evaluation_report": str(evaluation_path),
            "acceptance_report": str(acceptance_path),
            "dataset_yaml": str(evidence.dataset_yaml),
            "dataset_manifest": str(evidence.dataset_manifest),
        },
        "hashes": {
            **evidence.hashes,
            "acceptance_report_sha256": acceptance_hash,
        },
        "acceptance": {"predicted_axis": predicted_axis},
        "output": str(output),
        "formats": list(selected_formats),
        "options": options,
    }


def _exported_path(value: object, export_format: str) -> Path:
    current = value
    if isinstance(current, (list, tuple)):
        if not current:
            raise DeploymentError(f"{export_format} export returned no artifact")
        current = current[0]
    path = Path(str(current)).expanduser().resolve()
    if not path.is_file():
        raise DeploymentError(f"{export_format} export artifact not found: {path}")
    expected_suffix = ARTIFACT_SUFFIX_BY_FORMAT[export_format]
    if path.suffix.lower() != expected_suffix:
        raise DeploymentError(
            f"{export_format} export returned unexpected suffix: {path.suffix}"
        )
    return path


def _artifact_record(path: Path, artifact_format: str) -> dict[str, object]:
    return {
        "format": artifact_format,
        "filename": path.name,
        "sha256": _sha256(path),
        "bytes": path.stat().st_size,
    }


def execute_export(
    plan: dict[str, Any], *, model_factory: Callable[[str], Any] | None = None
) -> dict[str, Any]:
    try:
        first_format = str(plan["formats"][0])
        selected_device = str(plan["options"][first_format]["device"])
        fresh_plan = build_export_plan(
            Path(str(plan["inputs"]["config"])),
            Path(str(plan["inputs"]["weights"])),
            Path(str(plan["inputs"]["evaluation_report"])),
            Path(str(plan["inputs"]["acceptance_report"])),
            Path(str(plan["output"])),
            formats=tuple(str(item) for item in plan["formats"]),
            device=selected_device,
        )
    except (KeyError, IndexError, TypeError) as exc:
        raise DeploymentError("export plan is malformed or unbound") from exc
    if plan != fresh_plan:
        raise DeploymentError("export plan is stale or does not match current inputs")
    plan = fresh_plan
    output = _empty_output(Path(str(plan["output"])))
    output.mkdir(parents=True, exist_ok=True)
    weights = Path(str(plan["inputs"]["weights"])).resolve()
    source_copy = output / "yolo26_lab.pt"
    shutil.copy2(weights, source_copy)
    if _sha256(source_copy) != plan["hashes"]["weights_sha256"]:
        raise DeploymentError("copied weights do not match accepted weights")
    artifacts: dict[str, dict[str, object]] = {
        "pytorch": _artifact_record(source_copy, "pytorch")
    }

    if model_factory is None:
        os.environ.setdefault("YOLO_AUTOINSTALL", "false")
        try:
            from ultralytics import YOLO  # type: ignore
        except ImportError as exc:  # pragma: no cover - host dependency
            raise DeploymentError(
                "ultralytics is not installed; install the pinned perception environment"
            ) from exc
        model_factory = YOLO
    model = model_factory(str(source_copy))
    for export_format in plan["formats"]:
        exported = _exported_path(
            model.export(**plan["options"][export_format]), export_format
        )
        destination = output / f"yolo26_lab{exported.suffix.lower()}"
        if exported != destination:
            shutil.copy2(exported, destination)
        artifacts[export_format] = _artifact_record(destination, export_format)

    manifest = {
        "schema": MANIFEST_SCHEMA,
        "accepted": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "classes": list(CANONICAL_CLASSES),
        "source": {
            "hash_algorithm": "sha256",
            "weights_sha256": plan["hashes"]["weights_sha256"],
            "config_sha256": plan["hashes"]["config_sha256"],
            "dataset_yaml_sha256": plan["hashes"]["dataset_yaml_sha256"],
            "dataset_manifest_sha256": plan["hashes"]["dataset_manifest_sha256"],
            "dataset_sha256": plan["hashes"]["dataset_sha256"],
            "evaluation_report_sha256": plan["hashes"]["evaluation_report_sha256"],
            "acceptance_report_sha256": plan["hashes"]["acceptance_report_sha256"],
        },
        "artifacts": artifacts,
    }
    manifest_path = output / "deployment_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return {
        **plan,
        "mode": "completed",
        "ok": True,
        "manifest": str(manifest_path),
        "artifacts": artifacts,
    }


def verify_deployment_manifest(
    manifest_path: Path, weights_path: Path
) -> dict[str, object]:
    manifest_path, manifest, _manifest_hash = _load_json(
        manifest_path, "deployment manifest"
    )
    weights_path = _local_file(weights_path, "deployment weights")
    if (
        manifest.get("schema") != MANIFEST_SCHEMA
        or manifest.get("accepted") is not True
    ):
        raise DeploymentError("deployment manifest is not accepted")
    if tuple(manifest.get("classes") or ()) != CANONICAL_CLASSES:
        raise DeploymentError("deployment manifest class order is not canonical")
    source = manifest.get("source")
    required_source_hashes = (
        "weights_sha256",
        "config_sha256",
        "dataset_yaml_sha256",
        "dataset_manifest_sha256",
        "dataset_sha256",
        "evaluation_report_sha256",
        "acceptance_report_sha256",
    )
    if not isinstance(source, dict) or any(
        not _is_sha256(source.get(name)) for name in required_source_hashes
    ):
        raise DeploymentError("deployment manifest source is unbound or malformed")
    if source.get("hash_algorithm") != "sha256":
        raise DeploymentError("deployment manifest source hash algorithm is invalid")
    artifact_format = ARTIFACT_FORMAT_BY_SUFFIX.get(weights_path.suffix.lower())
    if artifact_format is None:
        raise DeploymentError(f"unsupported deployment artifact: {weights_path.suffix}")
    artifacts = manifest.get("artifacts")
    record = artifacts.get(artifact_format) if isinstance(artifacts, dict) else None
    if not isinstance(record, dict):
        raise DeploymentError(f"manifest has no {artifact_format} artifact")
    if record.get("format") != artifact_format:
        raise DeploymentError("deployment artifact format does not match manifest key")
    if record.get("filename") != weights_path.name:
        raise DeploymentError("deployment artifact filename does not match manifest")
    actual_hash = _sha256(weights_path)
    if record.get("sha256") != actual_hash:
        raise DeploymentError("deployment artifact hash does not match manifest")
    if record.get("bytes") != weights_path.stat().st_size:
        raise DeploymentError("deployment artifact size does not match manifest")
    pytorch_record = artifacts.get("pytorch") if isinstance(artifacts, dict) else None
    if (
        not isinstance(pytorch_record, dict)
        or pytorch_record.get("format") != "pytorch"
        or pytorch_record.get("filename") != "yolo26_lab.pt"
        or pytorch_record.get("sha256") != source["weights_sha256"]
        or not isinstance(pytorch_record.get("bytes"), int)
        or pytorch_record["bytes"] <= 0
    ):
        raise DeploymentError(
            "deployment weights are not bound to accepted source weights"
        )
    bundled_weights = manifest_path.parent / str(pytorch_record["filename"])
    if (
        not bundled_weights.is_file()
        or _sha256(bundled_weights) != source["weights_sha256"]
        or bundled_weights.stat().st_size != pytorch_record["bytes"]
    ):
        raise DeploymentError("bundled deployment weights are missing or stale")
    return {
        "schema": MANIFEST_SCHEMA,
        "ok": True,
        "accepted": True,
        "manifest": str(manifest_path),
        "weights": str(weights_path),
        "format": artifact_format,
        "sha256": actual_hash,
        "classes": list(CANONICAL_CLASSES),
    }


def _write_report(payload: dict[str, Any], path: Path | None) -> None:
    rendered = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if path is None:
        print(rendered, end="")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(rendered, encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    export_parser = subparsers.add_parser("export")
    export_parser.add_argument("--config", required=True, type=Path)
    export_parser.add_argument("--weights", required=True, type=Path)
    export_parser.add_argument("--evaluation-report", required=True, type=Path)
    export_parser.add_argument("--acceptance-report", required=True, type=Path)
    export_parser.add_argument("--output", required=True, type=Path)
    export_parser.add_argument("--formats", nargs="+", choices=SUPPORTED_FORMATS)
    export_parser.add_argument("--device", default=None)
    export_parser.add_argument("--dry-run", action="store_true")
    export_parser.add_argument("--report", type=Path, default=None)
    verify_parser = subparsers.add_parser("verify")
    verify_parser.add_argument("--manifest", required=True, type=Path)
    verify_parser.add_argument("--weights", required=True, type=Path)
    verify_parser.add_argument("--report", type=Path, default=None)
    return parser


def main(
    argv: list[str] | None = None,
    *,
    model_factory: Callable[[str], Any] | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "verify":
            payload = verify_deployment_manifest(args.manifest, args.weights)
        else:
            plan = build_export_plan(
                args.config,
                args.weights,
                args.evaluation_report,
                args.acceptance_report,
                args.output,
                formats=args.formats,
                device=args.device,
            )
            payload = (
                plan
                if args.dry_run
                else execute_export(plan, model_factory=model_factory)
            )
        _write_report(payload, args.report)
    except (DeploymentError, OSError, yaml.YAMLError) as exc:
        print(
            json.dumps({"schema": REPORT_SCHEMA, "ok": False, "error": str(exc)}),
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
