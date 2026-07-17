"""Build the offline YOLO26 readiness report for the TFG perception pipeline.

This command is intentionally offline: it only reads JSON manifests/reports and
optionally hashes a local weights artifact. It never imports ROS, never imports
Ultralytics, never opens images and never reaches the network.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from prepare_yolo26_lab_dataset import (
    CANONICAL_CLASSES,
    DatasetPreparationError,
    load_pipeline_config,
)

REPORT_SCHEMA = "tfg.yolo26.readiness.v1"
CAPTURE_SCHEMA = "tfg.yolo26.lab-capture.v1"
DATASET_AUDIT_SCHEMA = "tfg.yolo26.dataset-audit.v1"
TRAINING_SCHEMA = "tfg.yolo26.lab-training.v1"
EVALUATION_SCHEMA = "tfg.yolo26.lab-evaluation.v1"
ACCEPTANCE_SCHEMA = "tfg.yolo26.lab-acceptance.v1"
DEPLOYMENT_SCHEMA = "tfg.yolo26.deployment-manifest.v1"
ENV_LOCK_SCHEMA = "tfg.yolo26.python-env-lock.v1"
REVIEWED_IMPORT_SCHEMA = "tfg.yolo26.reviewed-annotation-import.v1"
HASH_ALGORITHM = "sha256"
DEFAULT_MAX_BENCHMARK_P95_MS = 250.0


@dataclass
class Gate:
    name: str
    ok: bool = True
    summary: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def fail(self, message: str) -> None:
        self.ok = False
        self.failures.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "summary": self.summary,
            "details": self.details,
            "failures": self.failures,
            "warnings": self.warnings,
        }


@dataclass(frozen=True)
class LoadedJson:
    path: Path
    sha256: str
    payload: dict[str, Any]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _is_remote(raw: str) -> bool:
    lowered = raw.strip().lower()
    return "://" in lowered or lowered.startswith(
        ("http:", "https:", "s3:", "gs:", "rtsp:")
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_json(payload: dict[str, Any]) -> str:
    rendered = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(rendered).hexdigest()


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    )


def _resolved_local_file(path: Path, gate: Gate, label: str) -> Path | None:
    raw = str(path)
    if _is_remote(raw):
        gate.fail(f"{label} must be a local file, not a remote reference")
        return None
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        gate.fail(f"{label} does not exist: {resolved}")
        return None
    return resolved


def _load_json(path: Path, gate: Gate, label: str) -> LoadedJson | None:
    resolved = _resolved_local_file(path, gate, label)
    if resolved is None:
        return None
    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        gate.fail(f"{label} is not valid JSON: {exc}")
        return None
    if not isinstance(payload, dict):
        gate.fail(f"{label} root must be a JSON object")
        return None
    try:
        digest = _sha256_file(resolved)
    except OSError as exc:
        gate.fail(f"could not hash {label}: {exc}")
        return None
    return LoadedJson(resolved, digest, payload)


def _stable_frames_hash(frames: Iterable[dict[str, Any]]) -> str:
    digest = hashlib.sha256()
    for frame in sorted(frames, key=lambda item: str(item.get("path", ""))):
        digest.update(str(frame.get("path", "")).encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(frame.get("sha256", "")).encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest()


def _classes_are_canonical(values: object) -> bool:
    return tuple(values or ()) == CANONICAL_CLASSES


def _missing_classes(values: object) -> list[str]:
    supplied = {str(item) for item in values or []}
    return [name for name in CANONICAL_CLASSES if name not in supplied]


def _artifact_format_for_suffix(path: Path) -> str | None:
    return {".pt": "pytorch", ".onnx": "onnx", ".engine": "engine"}.get(
        path.suffix.lower()
    )


def validate_capture_manifests(paths: list[Path]) -> tuple[Gate, dict[str, Any]]:
    gate = Gate("capture")
    captures: list[dict[str, Any]] = []
    target_classes: set[str] = set()
    person_sessions: list[str] = []
    if not paths:
        gate.fail("at least one capture_manifest.json is required")
        return gate, {"captures": captures, "target_classes": [], "person_sessions": []}

    for index, path in enumerate(paths, start=1):
        loaded = _load_json(path, gate, f"capture manifest #{index}")
        if loaded is None:
            continue
        payload = loaded.payload
        classes = [str(item) for item in payload.get("target_classes") or []]
        target_classes.update(classes)
        record = {
            "path": str(loaded.path),
            "sha256": loaded.sha256,
            "session_id": payload.get("session_id"),
            "target_classes": classes,
            "captured_frames": payload.get("captured_frames"),
        }
        captures.append(record)

        if payload.get("schema") != CAPTURE_SCHEMA:
            gate.fail(f"{loaded.path.name}: schema must be {CAPTURE_SCHEMA}")
        if payload.get("ok") is not True:
            gate.fail(f"{loaded.path.name}: capture was not successful")
        if not classes:
            gate.fail(f"{loaded.path.name}: target_classes must be non-empty")
        unknown = sorted(set(classes) - set(CANONICAL_CLASSES))
        if unknown:
            gate.fail(f"{loaded.path.name}: unknown target classes: {unknown}")
        if (
            not isinstance(payload.get("captured_frames"), int)
            or int(payload.get("captured_frames", 0)) <= 0
        ):
            gate.fail(f"{loaded.path.name}: captured_frames must be greater than zero")

        frames = payload.get("frames")
        hashes = payload.get("hashes")
        if not isinstance(frames, list) or len(frames) != int(
            payload.get("captured_frames", -1)
        ):
            gate.fail(f"{loaded.path.name}: frames list does not match captured_frames")
        elif not all(
            isinstance(frame, dict) and _is_sha256(frame.get("sha256"))
            for frame in frames
        ):
            gate.fail(f"{loaded.path.name}: every frame must declare a SHA-256 hash")
        if not isinstance(hashes, dict):
            gate.fail(f"{loaded.path.name}: hashes block is required")
        else:
            declared_frames_hash = hashes.get("frames_sha256")
            if not _is_sha256(declared_frames_hash):
                gate.fail(
                    f"{loaded.path.name}: hashes.frames_sha256 is missing or invalid"
                )
            elif (
                isinstance(frames, list)
                and _stable_frames_hash(frames) != declared_frames_hash
            ):
                gate.fail(
                    f"{loaded.path.name}: frames_sha256 does not match declared frame hashes"
                )
            declared_core_hash = hashes.get("manifest_core_sha256")
            core_payload = copy.deepcopy(payload)
            if isinstance(core_payload.get("hashes"), dict):
                core_payload["hashes"].pop("manifest_core_sha256", None)
            if not _is_sha256(declared_core_hash):
                gate.fail(
                    f"{loaded.path.name}: hashes.manifest_core_sha256 is missing or invalid"
                )
            elif _sha256_json(core_payload) != declared_core_hash:
                gate.fail(f"{loaded.path.name}: manifest_core_sha256 is inconsistent")

        safety = payload.get("safety")
        if not isinstance(safety, dict):
            gate.fail(f"{loaded.path.name}: safety block is required")
        else:
            if safety.get("ros_motion_access") != "none":
                gate.fail(
                    f"{loaded.path.name}: capture must not have ROS motion access"
                )
            if safety.get("models_downloaded") is not False:
                gate.fail(f"{loaded.path.name}: capture must not download models")
            if safety.get("source_modified") is not False:
                gate.fail(f"{loaded.path.name}: capture must not modify the source")

        if "person" in classes:
            consent = payload.get("person_consent")
            if not isinstance(consent, dict) or consent.get("verified") is not True:
                gate.fail(
                    f"{loaded.path.name}: person capture requires verified consent"
                )
            elif not _is_sha256(consent.get("consent_sha256")):
                gate.fail(
                    f"{loaded.path.name}: person consent hash is missing or invalid"
                )
            else:
                person_sessions.append(str(payload.get("session_id", loaded.path.name)))

    if gate.ok:
        gate.summary = f"{len(captures)} capture manifest(s) validated"
    gate.details = {
        "captures": captures,
        "target_classes": sorted(target_classes),
        "person_sessions_with_verified_consent": sorted(person_sessions),
    }
    return gate, gate.details


def validate_dataset_audit(path: Path) -> tuple[Gate, dict[str, Any]]:
    gate = Gate("dataset_audit")
    loaded = _load_json(path, gate, "dataset audit")
    if loaded is None:
        return gate, {}
    payload = loaded.payload
    if payload.get("schema") != DATASET_AUDIT_SCHEMA:
        gate.fail(f"dataset audit schema must be {DATASET_AUDIT_SCHEMA}")
    if payload.get("ok") is not True:
        gate.fail("dataset audit did not pass")
    if not _classes_are_canonical(payload.get("classes")):
        gate.fail("dataset audit classes must match the canonical YOLO26 class order")

    totals = payload.get("totals")
    if (
        not isinstance(totals, dict)
        or int(totals.get("images", 0)) <= 0
        or int(totals.get("annotations", 0)) <= 0
    ):
        gate.fail("dataset audit totals must contain images and annotations")
    splits = payload.get("splits")
    if not isinstance(splits, dict) or set(("train", "val", "test")) - set(splits):
        gate.fail("dataset audit must cover train, val and test splits")
    errors = payload.get("errors")
    if errors:
        gate.fail("dataset audit contains errors")

    class_balance = payload.get("class_balance")
    if not isinstance(class_balance, list):
        gate.fail("dataset audit class_balance is required")
    else:
        counts = {
            str(item.get("name")): int(item.get("count", 0))
            for item in class_balance
            if isinstance(item, dict)
        }
        missing = [name for name in CANONICAL_CLASSES if counts.get(name, 0) <= 0]
        if missing:
            gate.fail(
                "dataset audit has classes without annotations: " + ", ".join(missing)
            )

    if gate.ok:
        gate.summary = "dataset audit is canonical and complete"
    gate.details = {
        "path": str(loaded.path),
        "sha256": loaded.sha256,
        "classes": payload.get("classes"),
        "totals": payload.get("totals"),
    }
    return gate, {"payload": payload, "sha256": loaded.sha256, "path": loaded.path}


def validate_training(path: Path | None) -> tuple[Gate, dict[str, Any]]:
    gate = Gate("training_hash")
    details: dict[str, Any] = {}
    best_weights_hash: str | None = None
    if path is not None:
        loaded = _load_json(path, gate, "training report")
        if loaded is not None:
            payload = loaded.payload
            details["training_report"] = {
                "path": str(loaded.path),
                "sha256": loaded.sha256,
            }
            if payload.get("schema") != TRAINING_SCHEMA:
                gate.fail(f"training report schema must be {TRAINING_SCHEMA}")
            if payload.get("mode") != "completed" or payload.get("ok") is not True:
                gate.fail(
                    "training report must be completed successfully, not plan-only"
                )
            if "classes" in payload and not _classes_are_canonical(
                payload.get("classes")
            ):
                gate.fail("training report classes must be canonical")
            hashes = payload.get("hashes")
            if not isinstance(hashes, dict) or not _is_sha256(
                hashes.get("weights_sha256")
            ):
                gate.fail("training report must declare hashes.weights_sha256")
            else:
                details["seed_weights_sha256"] = str(hashes["weights_sha256"])

            artifacts = payload.get("artifacts")
            if not isinstance(artifacts, dict):
                gate.fail("completed training report must declare produced artifacts")
            else:
                verified_artifacts: dict[str, dict[str, object]] = {}
                for artifact_name in ("best", "last"):
                    record = artifacts.get(artifact_name)
                    if not isinstance(record, dict):
                        gate.fail(
                            f"completed training report must declare artifacts.{artifact_name}"
                        )
                        continue
                    raw_path = record.get("path")
                    if not isinstance(raw_path, str) or not raw_path:
                        gate.fail(
                            f"training artifacts.{artifact_name}.path is required"
                        )
                        continue
                    resolved = _resolved_local_file(
                        Path(raw_path), gate, f"training {artifact_name} weights"
                    )
                    declared_hash = record.get("sha256")
                    declared_bytes = record.get("bytes")
                    if not _is_sha256(declared_hash):
                        gate.fail(
                            f"training artifacts.{artifact_name}.sha256 is missing or invalid"
                        )
                    if not isinstance(declared_bytes, int) or declared_bytes <= 0:
                        gate.fail(
                            f"training artifacts.{artifact_name}.bytes must be greater than zero"
                        )
                    if resolved is None:
                        continue
                    actual_hash = _sha256_file(resolved)
                    actual_bytes = resolved.stat().st_size
                    if declared_hash != actual_hash:
                        gate.fail(
                            f"training {artifact_name} weights hash does not match report"
                        )
                    if declared_bytes != actual_bytes:
                        gate.fail(
                            f"training {artifact_name} weights size does not match report"
                        )
                    verified_artifacts[artifact_name] = {
                        "path": str(resolved),
                        "sha256": actual_hash,
                        "bytes": actual_bytes,
                    }
                    if artifact_name == "best":
                        best_weights_hash = actual_hash
                details["artifacts"] = verified_artifacts
    else:
        gate.fail("completed training report is required")

    if gate.ok:
        gate.summary = "completed training artifacts are present and hash-verified"
    details["best_weights_sha256"] = best_weights_hash
    return gate, details


def validate_runtime_benchmark(
    evaluation_payload: dict[str, Any] | None,
    *,
    device: str,
    max_p95_ms: float,
) -> Gate:
    gate = Gate("runtime_benchmark")
    if not math.isfinite(max_p95_ms) or max_p95_ms <= 0:
        gate.fail("runtime benchmark p95 budget must be a positive finite number")
        return gate
    latency = evaluation_payload.get("latency") if evaluation_payload else None
    label = "cpu" if device == "cpu" else "gpu"
    record = latency.get(label) if isinstance(latency, dict) else None
    if not isinstance(record, dict):
        gate.fail(f"{label} runtime benchmark is missing")
        return gate
    if record.get("status") != "measured":
        gate.fail(f"{label} runtime benchmark is unavailable")
        gate.details = {"device": device, "max_p95_ms": max_p95_ms, "record": record}
        return gate
    measured_device = str(record.get("device", ""))
    if device != label and measured_device != device:
        gate.fail(
            f"runtime benchmark device {measured_device or 'missing'} does not match {device}"
        )
    p95_ms = record.get("latency_ms_p95")
    fps = record.get("fps")
    if (
        not isinstance(p95_ms, (int, float))
        or not math.isfinite(float(p95_ms))
        or float(p95_ms) <= 0
    ):
        gate.fail(f"{label} runtime benchmark p95 latency is missing or invalid")
    elif float(p95_ms) > max_p95_ms:
        gate.fail(
            f"{label} runtime benchmark p95 {float(p95_ms):.3f} ms exceeds "
            f"{max_p95_ms:.3f} ms"
        )
    if (
        not isinstance(fps, (int, float))
        or not math.isfinite(float(fps))
        or float(fps) <= 0
    ):
        gate.fail(f"{label} runtime benchmark FPS is missing or invalid")
    if gate.ok:
        gate.summary = (
            f"{label} runtime benchmark is measured within {max_p95_ms:.3f} ms p95"
        )
    gate.details = {
        "device": device,
        "max_p95_ms": max_p95_ms,
        "record": record,
    }
    return gate


def validate_evaluation(
    path: Path, expected_weights_hash: str | None
) -> tuple[Gate, dict[str, Any]]:
    gate = Gate("evaluation")
    loaded = _load_json(path, gate, "evaluation report")
    if loaded is None:
        return gate, {}
    payload = loaded.payload
    if payload.get("schema") != EVALUATION_SCHEMA:
        gate.fail(f"evaluation report schema must be {EVALUATION_SCHEMA}")
    if payload.get("mode") != "completed" or payload.get("ok") is not True:
        gate.fail("evaluation report must be completed successfully")
    if not _classes_are_canonical(payload.get("classes")):
        gate.fail("evaluation classes must be canonical")
    hashes = payload.get("hashes")
    inputs = payload.get("inputs")
    verified_inputs: dict[str, Path] = {}
    if not isinstance(inputs, dict):
        gate.fail("evaluation inputs block is required")
    elif not isinstance(hashes, dict):
        gate.fail("evaluation hashes block is required")
    else:
        for name in ("config", "dataset_yaml", "dataset_manifest", "weights"):
            raw_path = inputs.get(name)
            declared_hash = hashes.get(f"{name}_sha256")
            if not isinstance(raw_path, str) or not raw_path:
                gate.fail(f"evaluation inputs.{name} is required")
                continue
            if not _is_sha256(declared_hash):
                gate.fail(f"evaluation hashes.{name}_sha256 is missing or invalid")
                continue
            resolved = _resolved_local_file(Path(raw_path), gate, f"evaluated {name}")
            if resolved is None:
                continue
            actual_hash = _sha256_file(resolved)
            if actual_hash != declared_hash:
                gate.fail(f"evaluation {name} hash does not match current file")
                continue
            verified_inputs[name] = resolved

    config: dict[str, Any] | None = None
    deployment_device = "cpu"
    config_path = verified_inputs.get("config")
    if config_path is not None:
        try:
            config = load_pipeline_config(config_path)
            deployment = config.get("deployment")
            export = deployment.get("export") if isinstance(deployment, dict) else None
            raw_device = (
                export.get("device", "cpu") if isinstance(export, dict) else "cpu"
            )
            if not isinstance(raw_device, str) or not raw_device.strip():
                raise DatasetPreparationError(
                    "deployment export device must be non-empty"
                )
            deployment_device = raw_device.strip()
        except DatasetPreparationError as exc:
            gate.fail(f"evaluated pipeline config is invalid: {exc}")

    dataset_yaml = verified_inputs.get("dataset_yaml")
    dataset_manifest = verified_inputs.get("dataset_manifest")
    if dataset_yaml is not None and dataset_manifest is not None:
        if dataset_manifest != dataset_yaml.parent / "dataset_manifest.json":
            gate.fail(
                "evaluation dataset manifest is not next to the evaluated dataset YAML"
            )
        try:
            manifest = json.loads(dataset_manifest.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            gate.fail(f"evaluated dataset manifest is invalid: {exc}")
        else:
            if not isinstance(manifest, dict) or manifest.get("ok") is not True:
                gate.fail("evaluated dataset manifest is not successful")
            elif not _classes_are_canonical(manifest.get("classes")):
                gate.fail("evaluated dataset manifest classes are not canonical")
            elif manifest.get("dataset_yaml") != str(dataset_yaml):
                gate.fail(
                    "evaluated dataset manifest references a different dataset YAML"
                )
            else:
                manifest_hashes = manifest.get("hashes")
                dataset_hash = (
                    hashes.get("dataset_sha256") if isinstance(hashes, dict) else None
                )
                if not _is_sha256(dataset_hash):
                    gate.fail("evaluation hashes.dataset_sha256 is missing or invalid")
                elif (
                    not isinstance(manifest_hashes, dict)
                    or manifest_hashes.get("dataset_sha256") != dataset_hash
                ):
                    gate.fail(
                        "evaluation dataset hash does not match prepared dataset manifest"
                    )

    evaluation_weights = (
        hashes.get("weights_sha256") if isinstance(hashes, dict) else None
    )
    if not _is_sha256(evaluation_weights):
        gate.fail("evaluation report must declare hashes.weights_sha256")
    elif (
        expected_weights_hash is not None
        and evaluation_weights != expected_weights_hash
    ):
        gate.fail("evaluation weights hash does not match training/weights hash")

    quality = payload.get("quality")
    if not isinstance(quality, dict):
        gate.fail("evaluation quality block is required")
    else:
        for metric in ("map50_95", "map50", "precision", "recall"):
            if not isinstance(quality.get(metric), (int, float)):
                gate.fail(f"evaluation quality.{metric} must be numeric")
        labels = quality.get("confusion_matrix_labels")
        if tuple(labels or ()) != (*CANONICAL_CLASSES, "background"):
            gate.fail(
                "evaluation confusion_matrix_labels must match canonical classes plus background"
            )

    if gate.ok:
        gate.summary = "evaluation completed with canonical class order"
    gate.details = {
        "path": str(loaded.path),
        "sha256": loaded.sha256,
        "weights_sha256": evaluation_weights,
        "config_sha256": (
            hashes.get("config_sha256") if isinstance(hashes, dict) else None
        ),
        "dataset_yaml_sha256": (
            hashes.get("dataset_yaml_sha256") if isinstance(hashes, dict) else None
        ),
        "dataset_manifest_sha256": (
            hashes.get("dataset_manifest_sha256") if isinstance(hashes, dict) else None
        ),
        "dataset_sha256": (
            hashes.get("dataset_sha256") if isinstance(hashes, dict) else None
        ),
        "deployment_device": deployment_device,
        "quality": payload.get("quality"),
    }
    return gate, {
        "payload": payload,
        "sha256": loaded.sha256,
        "weights_sha256": evaluation_weights,
        "config_sha256": (
            hashes.get("config_sha256") if isinstance(hashes, dict) else None
        ),
        "dataset_yaml_sha256": (
            hashes.get("dataset_yaml_sha256") if isinstance(hashes, dict) else None
        ),
        "dataset_manifest_sha256": (
            hashes.get("dataset_manifest_sha256") if isinstance(hashes, dict) else None
        ),
        "dataset_sha256": (
            hashes.get("dataset_sha256") if isinstance(hashes, dict) else None
        ),
        "deployment_device": deployment_device,
    }


def validate_reviewed_dataset(evaluation_payload: dict[str, Any] | None) -> Gate:
    gate = Gate("reviewed_dataset")
    inputs = evaluation_payload.get("inputs") if evaluation_payload else None
    hashes = evaluation_payload.get("hashes") if evaluation_payload else None
    if not isinstance(inputs, dict) or not isinstance(hashes, dict):
        gate.fail("evaluated dataset provenance is unavailable")
        return gate
    raw_manifest = inputs.get("dataset_manifest")
    if not isinstance(raw_manifest, str) or not raw_manifest:
        gate.fail("evaluated dataset manifest path is unavailable")
        return gate
    prepared_manifest = _resolved_local_file(
        Path(raw_manifest), gate, "evaluated dataset manifest"
    )
    if prepared_manifest is None:
        return gate
    try:
        prepared = json.loads(prepared_manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        gate.fail(f"evaluated dataset manifest is invalid: {exc}")
        return gate
    source_yaml = prepared.get("source_yaml") if isinstance(prepared, dict) else None
    if not isinstance(source_yaml, str) or not source_yaml:
        gate.fail("prepared dataset is not linked to a reviewed source YAML")
        return gate
    source_path = _resolved_local_file(Path(source_yaml), gate, "reviewed source YAML")
    if source_path is None:
        return gate
    review_path = source_path.parent / "reviewed_import_manifest.json"
    review = _load_json(review_path, gate, "reviewed import manifest")
    if review is None:
        return gate
    payload = review.payload
    if payload.get("schema") != REVIEWED_IMPORT_SCHEMA or payload.get("ok") is not True:
        gate.fail(
            "reviewed import manifest is not a successful reviewed dataset freeze"
        )
    if not _classes_are_canonical(payload.get("classes")):
        gate.fail("reviewed import manifest classes are not canonical")
    review_details = payload.get("review")
    if (
        not isinstance(review_details, dict)
        or not isinstance(review_details.get("accepted_images"), int)
        or review_details["accepted_images"] <= 0
        or not isinstance(review_details.get("explicit_decisions"), int)
        or review_details["explicit_decisions"] < review_details["accepted_images"]
    ):
        gate.fail("reviewed import manifest has no complete accepted review")
    safety = payload.get("safety")
    if not isinstance(safety, dict) or any(
        safety.get(key) is not expected
        for key, expected in {
            "offline_only": True,
            "autolabel_used": False,
            "network_used": False,
            "model_loaded": False,
            "training_started": False,
        }.items()
    ):
        gate.fail("reviewed import manifest safety boundary is invalid")
    review_hashes = payload.get("hashes")
    declared_core = (
        review_hashes.get("manifest_core_sha256")
        if isinstance(review_hashes, dict)
        else None
    )
    core_payload = copy.deepcopy(payload)
    if isinstance(core_payload.get("hashes"), dict):
        core_payload["hashes"].pop("manifest_core_sha256", None)
    if not _is_sha256(declared_core) or _sha256_json(core_payload) != declared_core:
        gate.fail("reviewed import manifest freeze hash is inconsistent")
    if not isinstance(review_hashes, dict) or review_hashes.get(
        "config_sha256"
    ) != hashes.get("config_sha256"):
        gate.fail("reviewed import manifest config hash does not match evaluation")
    if gate.ok:
        gate.summary = "frozen reviewed dataset is linked to the evaluated dataset"
    gate.details = {
        "path": str(review.path),
        "sha256": review.sha256,
        "source_yaml": str(source_path),
    }
    return gate


def validate_acceptance(
    path: Path, evaluation: dict[str, Any]
) -> tuple[Gate, dict[str, Any]]:
    gate = Gate("acceptance")
    loaded = _load_json(path, gate, "acceptance report")
    if loaded is None:
        return gate, {}
    payload = loaded.payload
    if payload.get("schema") != ACCEPTANCE_SCHEMA:
        gate.fail(f"acceptance report schema must be {ACCEPTANCE_SCHEMA}")
    if payload.get("accepted") is not True:
        gate.fail("acceptance gate did not pass")
    if not _classes_are_canonical(payload.get("required_classes")):
        gate.fail("acceptance report must require every canonical class")
    if payload.get("failing_required_classes") or payload.get("disable_classes"):
        gate.fail("acceptance report contains failing or disabled classes")
    source = payload.get("source")
    expected_source = {
        "evaluation_report_sha256": evaluation.get("sha256"),
        "config_sha256": evaluation.get("config_sha256"),
        "weights_sha256": evaluation.get("weights_sha256"),
        "dataset_yaml_sha256": evaluation.get("dataset_yaml_sha256"),
        "dataset_manifest_sha256": evaluation.get("dataset_manifest_sha256"),
        "dataset_sha256": evaluation.get("dataset_sha256"),
    }
    if not isinstance(source, dict) or any(
        source.get(name) != expected for name, expected in expected_source.items()
    ):
        gate.fail("acceptance report source hashes do not match evaluation")
    per_class = payload.get("per_class")
    if isinstance(per_class, list):
        missing = _missing_classes(
            [item.get("class") for item in per_class if isinstance(item, dict)]
        )
        if missing:
            gate.fail("acceptance report misses classes: " + ", ".join(missing))
        for item in per_class:
            if (
                isinstance(item, dict)
                and item.get("required") is True
                and item.get("passed") is not True
            ):
                gate.fail(f"required class did not pass: {item.get('class')}")

    if gate.ok:
        gate.summary = "per-class acceptance passed"
    gate.details = {
        "path": str(loaded.path),
        "sha256": loaded.sha256,
        "required_classes": payload.get("required_classes"),
    }
    return gate, {"payload": payload, "sha256": loaded.sha256}


def validate_deployment_manifest(
    path: Path,
    *,
    weights_hash: str | None,
    evaluation_sha256: str | None,
    acceptance_sha256: str | None,
    weights_path: Path | None,
    evaluation: dict[str, Any],
) -> tuple[Gate, dict[str, Any]]:
    gate = Gate("deployment_manifest")
    deployment_weights_hash: str | None = None
    loaded = _load_json(path, gate, "deployment manifest")
    if loaded is None:
        return gate, {}
    payload = loaded.payload
    if payload.get("schema") != DEPLOYMENT_SCHEMA:
        gate.fail(f"deployment manifest schema must be {DEPLOYMENT_SCHEMA}")
    if payload.get("accepted") is not True:
        gate.fail("deployment manifest is not accepted")
    if not _classes_are_canonical(payload.get("classes")):
        gate.fail("deployment manifest classes must be canonical")
    source = payload.get("source")
    if not isinstance(source, dict):
        gate.fail("deployment manifest source block is required")
    else:
        if source.get("hash_algorithm") != HASH_ALGORITHM:
            gate.fail("deployment source hash algorithm is invalid")
        if not _is_sha256(source.get("weights_sha256")):
            gate.fail("deployment source.weights_sha256 is missing or invalid")
        elif weights_hash is not None and source["weights_sha256"] != weights_hash:
            gate.fail(
                "deployment source weights hash does not match training/evaluation"
            )
        if (
            evaluation_sha256 is not None
            and source.get("evaluation_report_sha256") != evaluation_sha256
        ):
            gate.fail("deployment source evaluation report hash is inconsistent")
        if (
            acceptance_sha256 is not None
            and source.get("acceptance_report_sha256") != acceptance_sha256
        ):
            gate.fail("deployment source acceptance report hash is inconsistent")
        for name in (
            "config_sha256",
            "dataset_yaml_sha256",
            "dataset_manifest_sha256",
            "dataset_sha256",
        ):
            if not _is_sha256(source.get(name)):
                gate.fail(f"deployment source.{name} is missing or invalid")
            elif source.get(name) != evaluation.get(name):
                gate.fail(f"deployment source {name} does not match evaluation")

    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, dict):
        gate.fail("deployment artifacts block is required")
    else:
        for required in ("pytorch", "onnx"):
            record = artifacts.get(required)
            if not isinstance(record, dict):
                gate.fail(f"deployment manifest must include {required} artifact")
                continue
            if record.get("format") != required:
                gate.fail(f"{required} artifact format is inconsistent")
            if not isinstance(record.get("filename"), str) or not record["filename"]:
                gate.fail(f"{required} artifact filename is required")
            if not _is_sha256(record.get("sha256")):
                gate.fail(f"{required} artifact sha256 is missing or invalid")
            if not isinstance(record.get("bytes"), int) or record["bytes"] <= 0:
                gate.fail(f"{required} artifact bytes must be greater than zero")
        if weights_path is not None:
            resolved = _resolved_local_file(weights_path, gate, "deployment weights")
            if resolved is not None:
                deployment_weights_hash = _sha256_file(resolved)
                artifact_format = _artifact_format_for_suffix(resolved)
                if artifact_format is None:
                    gate.fail(
                        f"unsupported deployment weights suffix: {resolved.suffix}"
                    )
                else:
                    record = artifacts.get(artifact_format)
                    if not isinstance(record, dict):
                        gate.fail(
                            f"deployment manifest has no {artifact_format} artifact for weights path"
                        )
                    else:
                        if record.get("filename") != resolved.name:
                            gate.fail(
                                "deployment artifact filename does not match weights path"
                            )
                        if record.get("sha256") != deployment_weights_hash:
                            gate.fail(
                                "deployment artifact hash does not match weights path"
                            )
                        if record.get("bytes") != resolved.stat().st_size:
                            gate.fail(
                                "deployment artifact size does not match weights path"
                            )
        else:
            gate.fail("deployment weights path is required")

    if gate.ok:
        gate.summary = "deployment manifest is accepted and hash-linked"
    gate.details = {
        "path": str(loaded.path),
        "sha256": loaded.sha256,
        "artifact_formats": sorted(artifacts) if isinstance(artifacts, dict) else [],
        "source": payload.get("source"),
    }
    return gate, {
        "payload": payload,
        "sha256": loaded.sha256,
        "weights_sha256": deployment_weights_hash,
    }


def validate_env_lock(path: Path) -> tuple[Gate, dict[str, Any]]:
    gate = Gate("env_lock")
    loaded = _load_json(path, gate, "perception env lock")
    if loaded is None:
        return gate, {}
    payload = loaded.payload
    if payload.get("schema") != ENV_LOCK_SCHEMA:
        gate.fail(f"perception env lock schema must be {ENV_LOCK_SCHEMA}")
    if (
        not isinstance(payload.get("requested_ultralytics_spec"), str)
        or not payload["requested_ultralytics_spec"].strip()
    ):
        gate.fail("env lock must include requested_ultralytics_spec")
    resolved = payload.get("resolved")
    if not isinstance(resolved, dict):
        gate.fail("env lock resolved block is required")
    else:
        for package in ("ultralytics", "torch"):
            if (
                not isinstance(resolved.get(package), str)
                or resolved[package] == "not-installed"
            ):
                gate.fail(f"env lock must resolve {package}")
        if resolved.get("opencv-python") == "not-installed":
            gate.warn(
                "opencv-python is not installed in the lock; runtime may rely on system cv2 packages"
            )
    if not isinstance(payload.get("freeze"), str) or not payload["freeze"].strip():
        gate.fail("env lock must reference its pip freeze file")

    if gate.ok:
        gate.summary = "perception Python environment is locked"
    gate.details = {
        "path": str(loaded.path),
        "sha256": loaded.sha256,
        "requested_ultralytics_spec": payload.get("requested_ultralytics_spec"),
        "resolved": payload.get("resolved"),
    }
    return gate, {"payload": payload, "sha256": loaded.sha256}


def validate_person_governance(
    capture_details: dict[str, Any],
    acceptance_payload: dict[str, Any] | None,
) -> Gate:
    gate = Gate("person_governance")
    target_classes = set(capture_details.get("target_classes") or [])
    person_sessions = capture_details.get("person_sessions_with_verified_consent") or []
    if "person" in target_classes and not person_sessions:
        gate.fail("person appears in capture manifests without verified consent")
    if (
        acceptance_payload is not None
        and "person" in (acceptance_payload.get("required_classes") or [])
        and not person_sessions
    ):
        gate.warn(
            "person is accepted by the detector but no local person capture manifest was supplied"
        )
    if gate.ok:
        gate.summary = "person data governance is explicit"
    gate.details = {
        "person_in_capture": "person" in target_classes,
        "verified_person_capture_sessions": person_sessions,
        "person_required_by_acceptance": (
            acceptance_payload is not None
            and "person" in (acceptance_payload.get("required_classes") or [])
        ),
    }
    return gate


def build_readiness_report(
    *,
    capture_manifests: list[Path],
    dataset_audit: Path,
    training_report: Path | None,
    weights: Path | None,
    evaluation_report: Path,
    acceptance_report: Path,
    deployment_manifest: Path,
    env_lock: Path,
    benchmark_device: str | None = None,
    max_benchmark_p95_ms: float = DEFAULT_MAX_BENCHMARK_P95_MS,
) -> dict[str, Any]:
    capture_gate, capture_details = validate_capture_manifests(capture_manifests)
    dataset_gate, _dataset = validate_dataset_audit(dataset_audit)
    training_gate, training = validate_training(training_report)
    best_weights_hash = training.get("best_weights_sha256")
    evaluation_gate, evaluation = validate_evaluation(
        evaluation_report, best_weights_hash
    )
    required_benchmark_device = benchmark_device or str(
        evaluation.get("deployment_device") or "cpu"
    )
    benchmark_gate = validate_runtime_benchmark(
        evaluation.get("payload"),
        device=required_benchmark_device,
        max_p95_ms=max_benchmark_p95_ms,
    )
    reviewed_dataset_gate = validate_reviewed_dataset(evaluation.get("payload"))
    acceptance_gate, acceptance = validate_acceptance(acceptance_report, evaluation)
    deployment_gate, deployment = validate_deployment_manifest(
        deployment_manifest,
        weights_hash=best_weights_hash or evaluation.get("weights_sha256"),
        evaluation_sha256=evaluation.get("sha256"),
        acceptance_sha256=acceptance.get("sha256"),
        weights_path=weights,
        evaluation=evaluation,
    )
    env_gate, _env = validate_env_lock(env_lock)
    person_gate = validate_person_governance(capture_details, acceptance.get("payload"))
    gates = {
        gate.name: gate
        for gate in (
            capture_gate,
            dataset_gate,
            training_gate,
            evaluation_gate,
            benchmark_gate,
            reviewed_dataset_gate,
            acceptance_gate,
            deployment_gate,
            env_gate,
            person_gate,
        )
    }
    failures = [
        f"{name}: {failure}"
        for name, gate in gates.items()
        for failure in gate.failures
    ]
    warnings = [
        f"{name}: {warning}"
        for name, gate in gates.items()
        for warning in gate.warnings
    ]
    ready = not failures
    return {
        "schema": REPORT_SCHEMA,
        "ready": ready,
        "generated_at_utc": _utc_now(),
        "classes": list(CANONICAL_CLASSES),
        "hash_algorithm": HASH_ALGORITHM,
        "runtime_policy": {
            "benchmark_device": required_benchmark_device,
            "max_benchmark_p95_ms": max_benchmark_p95_ms,
        },
        "inputs": {
            "capture_manifests": [
                str(path.expanduser().resolve()) for path in capture_manifests
            ],
            "dataset_audit": str(dataset_audit.expanduser().resolve()),
            "training_report": (
                str(training_report.expanduser().resolve()) if training_report else None
            ),
            "weights": str(weights.expanduser().resolve()) if weights else None,
            "evaluation_report": str(evaluation_report.expanduser().resolve()),
            "acceptance_report": str(acceptance_report.expanduser().resolve()),
            "deployment_manifest": str(deployment_manifest.expanduser().resolve()),
            "env_lock": str(env_lock.expanduser().resolve()),
        },
        "hashes": {
            "weights_sha256": deployment.get("weights_sha256"),
            "training_best_weights_sha256": best_weights_hash,
            "deployment_weights_sha256": deployment.get("weights_sha256"),
            "evaluation_report_sha256": evaluation.get("sha256"),
            "acceptance_report_sha256": acceptance.get("sha256"),
            "deployment_manifest_sha256": deployment.get("sha256"),
        },
        "gates": {name: gate.to_dict() for name, gate in gates.items()},
        "failures": failures,
        "warnings": warnings,
    }


def report_to_json(report: dict[str, Any], *, compact: bool = False) -> str:
    return json.dumps(
        report,
        ensure_ascii=True,
        indent=None if compact else 2,
        sort_keys=True,
    )


def report_to_markdown(report: dict[str, Any]) -> str:
    status = "READY" if report["ready"] else "NOT READY"
    lines = [
        "# YOLO26 readiness report",
        "",
        f"- Schema: `{report['schema']}`",
        f"- Status: **{status}**",
        f"- Generated: `{report['generated_at_utc']}`",
        f"- Classes: {', '.join(report['classes'])}",
        "",
        "## Gates",
        "",
        "| Gate | Status | Summary |",
        "| --- | --- | --- |",
    ]
    for name, gate in report["gates"].items():
        gate_status = "PASS" if gate["ok"] else "FAIL"
        summary = gate["summary"] or "-"
        lines.append(f"| `{name}` | {gate_status} | {summary} |")
    lines.extend(["", "## Failures", ""])
    if report["failures"]:
        lines.extend(f"- {item}" for item in report["failures"])
    else:
        lines.append("- none")
    lines.extend(["", "## Warnings", ""])
    if report["warnings"]:
        lines.extend(f"- {item}" for item in report["warnings"])
    else:
        lines.append("- none")
    lines.extend(["", "## Hashes", ""])
    for key, value in report["hashes"].items():
        lines.append(f"- `{key}`: `{value or 'missing'}`")
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-manifest", action="append", default=[], type=Path)
    parser.add_argument("--dataset-audit", required=True, type=Path)
    parser.add_argument("--training-report", type=Path, default=None)
    parser.add_argument("--weights", type=Path, default=None)
    parser.add_argument("--evaluation-report", required=True, type=Path)
    parser.add_argument("--acceptance-report", required=True, type=Path)
    parser.add_argument("--deployment-manifest", required=True, type=Path)
    parser.add_argument("--env-lock", required=True, type=Path)
    parser.add_argument(
        "--max-benchmark-p95-ms",
        type=float,
        default=DEFAULT_MAX_BENCHMARK_P95_MS,
    )
    parser.add_argument("--output", "--report", dest="output", type=Path, default=None)
    parser.add_argument(
        "--markdown-output",
        "--markdown",
        dest="markdown_output",
        type=Path,
        default=None,
    )
    parser.add_argument("--compact", action="store_true")
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="always exit 0 after writing the report",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = build_readiness_report(
        capture_manifests=args.capture_manifest,
        dataset_audit=args.dataset_audit,
        training_report=args.training_report,
        weights=args.weights,
        evaluation_report=args.evaluation_report,
        acceptance_report=args.acceptance_report,
        deployment_manifest=args.deployment_manifest,
        env_lock=args.env_lock,
        max_benchmark_p95_ms=args.max_benchmark_p95_ms,
    )
    json_output = report_to_json(report, compact=args.compact) + "\n"
    markdown_output = report_to_markdown(report)
    if args.output is None:
        print(json_output, end="")
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json_output, encoding="utf-8")
    markdown_path = args.markdown_output
    if markdown_path is None and args.output is not None:
        markdown_path = args.output.with_suffix(".md")
    if markdown_path is not None:
        markdown_path.parent.mkdir(parents=True, exist_ok=True)
        markdown_path.write_text(markdown_output, encoding="utf-8")
    return 0 if report["ready"] or args.report_only else 1


if __name__ == "__main__":
    raise SystemExit(main())
