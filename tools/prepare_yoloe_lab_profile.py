#!/usr/bin/env python3
"""Prepare and audit the offline YOLOE profile for basic laboratory objects.

The normal operation validates a locally prepared prompted YOLOE checkpoint.
It never accepts model identifiers or URLs and runs a second, network-blocked
process to prove that the checkpoint reloads with its prompt classes persisted.
``--rebuild`` is explicit, still network-blocked, and only succeeds when all
YOLOE resources are already available locally.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence


REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "tfg.perception.yoloe-lab-profile-report.v1"
PROFILE_SCHEMA = "tfg.perception.yoloe-lab-object-profile.v1"
EXPECTATIONS_SCHEMA = "tfg.perception.yoloe-quality-expectations.v1"
IMAGE_SUFFIXES = {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
SHA256_LENGTH = 64


class ProfileError(RuntimeError):
    """Raised for an invalid, missing, or non-reproducible local profile."""


@dataclass(frozen=True)
class Profile:
    profile_id: str
    model_family: str
    model_variant: str
    source_weights: str
    text_encoder: str
    prepared_weights: str
    prompt_classes: tuple[str, ...]
    canonical_classes: dict[str, str]
    runtime_constraints: dict[str, Any]


@dataclass(frozen=True)
class QualityThresholds:
    min_presence_recall: float = 1.0
    min_per_class_recall: float = 1.0
    min_required_class_coverage: float = 1.0
    max_false_positive_presence: int = 0
    max_false_positive_rate: float = 0.0


@dataclass(frozen=True)
class ImageExpectation:
    sha256: str
    basename: str | None
    expected_classes: tuple[str, ...]
    forbidden_classes: tuple[str, ...]


@dataclass(frozen=True)
class QualityExpectations:
    manifest_sha256: str
    required_classes: tuple[str, ...]
    thresholds: QualityThresholds
    images: tuple[ImageExpectation, ...]


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _private_sha256(path: Path, label: str) -> str:
    try:
        return _sha256(path)
    except OSError as exc:
        raise ProfileError(f"unable to hash private {label}") from exc


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == SHA256_LENGTH
        and value == value.lower()
        and all(character in "0123456789abcdef" for character in value)
    )


def _strict_json_object(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise ProfileError(f"{label} not found")

    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ProfileError(f"{label} contains duplicate JSON keys")
            result[key] = value
        return result

    def reject_constant(value: str) -> None:
        raise ProfileError(f"{label} contains a non-finite number: {value}")

    try:
        payload = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=reject_duplicates,
            parse_constant=reject_constant,
        )
    except ProfileError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ProfileError(f"invalid {label} JSON") from exc
    if not isinstance(payload, dict):
        raise ProfileError(f"{label} must be a JSON object")
    return payload


def _is_remote(value: str) -> bool:
    lowered = value.strip().lower()
    return "://" in lowered or lowered.startswith(("http:", "https:", "s3:"))


def _resolve_repo_file(
    repo_root: Path, value: str, field: str, *, require_file: bool = True
) -> Path:
    if not isinstance(value, str) or not value.strip() or _is_remote(value):
        raise ProfileError(f"{field} must be a non-empty local relative path")
    candidate = Path(value)
    if candidate.is_absolute():
        raise ProfileError(f"{field} must be relative to the repository")
    resolved = (repo_root / candidate).resolve()
    try:
        resolved.relative_to(repo_root.resolve())
    except ValueError as exc:
        raise ProfileError(f"{field} escapes the repository") from exc
    if require_file and (not resolved.is_file() or resolved.stat().st_size <= 0):
        raise ProfileError(f"{field} is missing or empty: {resolved}")
    return resolved


def _labels_from_names(names: Any) -> tuple[str, ...]:
    if isinstance(names, dict):
        try:
            ordered = [names[index] for index in range(len(names))]
        except KeyError as exc:
            raise ProfileError(
                "model labels must have contiguous numeric keys"
            ) from exc
    elif isinstance(names, (list, tuple)):
        ordered = list(names)
    else:
        raise ProfileError("model does not expose a supported names mapping")
    if not all(isinstance(label, str) and label.strip() for label in ordered):
        raise ProfileError("model labels must be non-empty strings")
    return tuple(str(label) for label in ordered)


def _validate_class_list(
    value: object,
    field: str,
    *,
    known_classes: set[str],
    allow_empty: bool,
) -> tuple[str, ...]:
    if not isinstance(value, list) or (not value and not allow_empty):
        qualifier = "non-empty " if not allow_empty else ""
        raise ProfileError(f"{field} must be a {qualifier}list")
    if not all(isinstance(item, str) and item.strip() for item in value):
        raise ProfileError(f"{field} must contain non-empty strings")
    classes = tuple(str(item) for item in value)
    if len(classes) != len(set(classes)):
        raise ProfileError(f"{field} must not contain duplicates")
    unknown = set(classes) - known_classes
    if unknown:
        raise ProfileError(f"{field} contains unknown prompt classes")
    return classes


def _ratio_threshold(value: object, field: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or not 0.0 <= float(value) <= 1.0
    ):
        raise ProfileError(f"{field} must be a finite number in [0, 1]")
    return float(value)


def _count_threshold(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ProfileError(f"{field} must be a non-negative integer")
    return value


def load_quality_expectations(
    path: Path,
    expected_sha256: str,
    prompt_classes: Sequence[str],
) -> QualityExpectations:
    """Load a private, content-bound quality manifest without exposing its path."""

    if not _is_sha256(expected_sha256):
        raise ProfileError(
            "expectations SHA-256 must be 64 lowercase hexadecimal characters"
        )
    actual_sha256 = (
        _private_sha256(path, "expectations manifest") if path.is_file() else None
    )
    if actual_sha256 != expected_sha256:
        raise ProfileError("expectations manifest SHA-256 mismatch")
    payload = _strict_json_object(path, "expectations manifest")
    allowed_top_level = {
        "schema",
        "required_classes",
        "thresholds",
        "images",
    }
    if set(payload) != allowed_top_level:
        raise ProfileError("expectations manifest has missing or unknown fields")
    if payload.get("schema") != EXPECTATIONS_SCHEMA:
        raise ProfileError("unexpected expectations manifest schema")

    known_classes = set(prompt_classes)
    required_classes = _validate_class_list(
        payload.get("required_classes"),
        "required_classes",
        known_classes=known_classes,
        allow_empty=False,
    )
    raw_thresholds = payload.get("thresholds")
    if not isinstance(raw_thresholds, dict):
        raise ProfileError("thresholds must be a JSON object")
    threshold_fields = {
        "min_presence_recall",
        "min_per_class_recall",
        "min_required_class_coverage",
        "max_false_positive_presence",
        "max_false_positive_rate",
    }
    if set(raw_thresholds) != threshold_fields:
        raise ProfileError("thresholds has missing or unknown fields")
    thresholds = QualityThresholds(
        min_presence_recall=_ratio_threshold(
            raw_thresholds["min_presence_recall"], "min_presence_recall"
        ),
        min_per_class_recall=_ratio_threshold(
            raw_thresholds["min_per_class_recall"], "min_per_class_recall"
        ),
        min_required_class_coverage=_ratio_threshold(
            raw_thresholds["min_required_class_coverage"],
            "min_required_class_coverage",
        ),
        max_false_positive_presence=_count_threshold(
            raw_thresholds["max_false_positive_presence"],
            "max_false_positive_presence",
        ),
        max_false_positive_rate=_ratio_threshold(
            raw_thresholds["max_false_positive_rate"],
            "max_false_positive_rate",
        ),
    )

    raw_images = payload.get("images")
    if not isinstance(raw_images, list) or not raw_images:
        raise ProfileError("images must be a non-empty list")
    expectations: list[ImageExpectation] = []
    basenames: set[str] = set()
    hashes: set[str] = set()
    for entry in raw_images:
        if not isinstance(entry, dict):
            raise ProfileError("each image expectation must be a JSON object")
        allowed_entry_fields = {
            "sha256",
            "basename",
            "expected_classes",
            "forbidden_classes",
        }
        if not {"sha256", "expected_classes"}.issubset(entry) or (
            set(entry) - allowed_entry_fields
        ):
            raise ProfileError("image expectation has missing or unknown fields")
        image_sha256 = entry["sha256"]
        if not _is_sha256(image_sha256):
            raise ProfileError("image expectation SHA-256 is invalid")
        if image_sha256 in hashes:
            raise ProfileError("image expectations contain duplicate SHA-256 selectors")
        hashes.add(image_sha256)
        basename = entry.get("basename")
        if basename is not None:
            if (
                not isinstance(basename, str)
                or not basename.strip()
                or Path(basename).name != basename
            ):
                raise ProfileError("image expectation basename is invalid")
            if basename in basenames:
                raise ProfileError("image expectations contain duplicate basenames")
            basenames.add(basename)
        expected_classes = _validate_class_list(
            entry.get("expected_classes"),
            "expected_classes",
            known_classes=known_classes,
            allow_empty=True,
        )
        forbidden_classes = _validate_class_list(
            entry.get("forbidden_classes", []),
            "forbidden_classes",
            known_classes=known_classes,
            allow_empty=True,
        )
        if set(expected_classes) & set(forbidden_classes):
            raise ProfileError(
                "expected_classes and forbidden_classes must be disjoint"
            )
        expectations.append(
            ImageExpectation(
                sha256=image_sha256,
                basename=basename,
                expected_classes=expected_classes,
                forbidden_classes=forbidden_classes,
            )
        )
    return QualityExpectations(
        manifest_sha256=actual_sha256,
        required_classes=required_classes,
        thresholds=thresholds,
        images=tuple(expectations),
    )


def load_profile(path: Path) -> Profile:
    if not path.is_file():
        raise ProfileError(f"profile not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProfileError(f"invalid profile JSON: {path}") from exc
    if not isinstance(payload, dict) or payload.get("schema") != PROFILE_SCHEMA:
        raise ProfileError("unexpected YOLOE profile schema")

    prompts = payload.get("prompt_classes")
    canonical = payload.get("canonical_classes")
    constraints = payload.get("runtime_constraints")
    if (
        not isinstance(prompts, list)
        or not prompts
        or not all(isinstance(item, str) and item.strip() for item in prompts)
    ):
        raise ProfileError("prompt_classes must be a non-empty string list")
    if len(prompts) != len(set(prompts)):
        raise ProfileError("prompt_classes must not contain duplicates")
    if not isinstance(canonical, dict) or set(canonical) != set(prompts):
        raise ProfileError("canonical_classes must cover exactly prompt_classes")
    if not all(
        isinstance(value, str) and value.strip() for value in canonical.values()
    ):
        raise ProfileError("canonical_classes values must be non-empty strings")
    if not isinstance(constraints, dict) or constraints.get("offline_only") is not True:
        raise ProfileError("runtime_constraints must require offline_only")
    if constraints.get("movement_authority") != "none":
        raise ProfileError("YOLOE lab profile must not grant movement authority")

    required_strings = (
        "profile_id",
        "model_family",
        "model_variant",
        "source_weights",
        "text_encoder",
        "prepared_weights",
    )
    if not all(
        isinstance(payload.get(key), str) and payload[key].strip()
        for key in required_strings
    ):
        raise ProfileError("profile has missing required string fields")
    if payload["model_family"] != "yoloe":
        raise ProfileError("profile model_family must be yoloe")
    return Profile(
        profile_id=payload["profile_id"],
        model_family=payload["model_family"],
        model_variant=payload["model_variant"],
        source_weights=payload["source_weights"],
        text_encoder=payload["text_encoder"],
        prepared_weights=payload["prepared_weights"],
        prompt_classes=tuple(prompts),
        canonical_classes={str(key): str(value) for key, value in canonical.items()},
        runtime_constraints=dict(constraints),
    )


@contextmanager
def network_blocked() -> Iterator[None]:
    """Reject socket creation so optional upstream helpers cannot download."""

    original_socket = socket.socket
    original_connection = socket.create_connection

    def blocked(*_args: Any, **_kwargs: Any) -> Any:
        raise ProfileError("network access is disabled for the YOLOE lab profile")

    socket.socket = blocked  # type: ignore[assignment]
    socket.create_connection = blocked  # type: ignore[assignment]
    try:
        yield
    finally:
        socket.socket = original_socket  # type: ignore[assignment]
        socket.create_connection = original_connection  # type: ignore[assignment]


@contextmanager
def working_directory(path: Path) -> Iterator[None]:
    """Let Ultralytics resolve its required local text encoder beside weights."""

    previous = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


def _offline_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment.update(
        {
            "ULTRALYTICS_OFFLINE": "1",
            "YOLO_OFFLINE": "1",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "WANDB_DISABLED": "true",
        }
    )
    return environment


def inspect_prepared_model(
    weights: Path,
    expected_labels: Sequence[str],
    *,
    model_factory: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    if not weights.is_file() or weights.stat().st_size <= 0:
        raise ProfileError(f"prepared weights are missing or empty: {weights}")
    if model_factory is None:
        try:
            from ultralytics import YOLO  # type: ignore
        except ImportError as exc:  # pragma: no cover - host dependency
            raise ProfileError(
                "Ultralytics is not installed in this environment"
            ) from exc
        model_factory = YOLO
    with network_blocked():
        model = model_factory(str(weights.resolve()))
    labels = _labels_from_names(getattr(model, "names", None))
    if tuple(expected_labels) != labels:
        raise ProfileError(
            "prepared model labels differ from the profile: "
            f"expected {list(expected_labels)}, got {list(labels)}"
        )
    model_type = type(model).__name__
    if "YOLOE" not in model_type.upper():
        raise ProfileError(f"prepared model must reload as YOLOE, got {model_type}")
    return {
        "model_type": model_type,
        "labels": list(labels),
        "weights": {
            "path": str(weights.resolve()),
            "bytes": weights.stat().st_size,
            "sha256": _sha256(weights),
        },
    }


def rebuild_prepared_model(
    source: Path,
    target: Path,
    prompts: Sequence[str],
    *,
    text_encoder: Path,
) -> Path:
    """Persist local prompts to a YOLOE checkpoint without permitting network I/O."""

    if not source.is_file() or source.stat().st_size <= 0:
        raise ProfileError(f"source weights are missing or empty: {source}")
    if (
        not text_encoder.is_file()
        or text_encoder.stat().st_size <= 0
        or text_encoder.name != "mobileclip2_b.ts"
        or text_encoder.parent != source.parent
    ):
        raise ProfileError(
            "the local mobileclip2_b.ts text encoder must exist beside source weights"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    # Importing Torch loads Python's ssl module, which subclasses socket. Network
    # blocking starts only after that local import boundary, before YOLOE loads
    # weights or resolves its text encoder.
    try:
        from ultralytics import YOLOE  # type: ignore
    except ImportError as exc:  # pragma: no cover - host dependency
        raise ProfileError("Ultralytics YOLOE support is not installed") from exc
    # `set_classes` resolves mobileclip2_b.ts through Ultralytics' local asset
    # lookup. Keeping the cwd at the source directory makes that dependency
    # explicit and prevents a hidden fallback to a cache or the network.
    with working_directory(source.parent), network_blocked():
        model = YOLOE(str(source.resolve()))
        model.set_classes(list(prompts))
        with tempfile.TemporaryDirectory(dir=target.parent) as temp_dir:
            staged = Path(temp_dir) / target.name
            model.save(str(staged))
            if not staged.is_file() or staged.stat().st_size <= 0:
                raise ProfileError("YOLOE did not create a prompted checkpoint")
            os.replace(staged, target)
    return target.resolve()


def _resolve_images(values: Sequence[str]) -> list[Path]:
    images: list[Path] = []
    for raw in values:
        if _is_remote(raw):
            raise ProfileError("audit images must be local files or directories")
        candidate = Path(raw).expanduser()
        if candidate.is_dir():
            images.extend(
                path
                for path in candidate.rglob("*")
                if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
            )
        elif candidate.is_file() and candidate.suffix.lower() in IMAGE_SUFFIXES:
            images.append(candidate)
        else:
            raise ProfileError("unsupported local audit image")
    resolved = sorted((path.resolve() for path in images), key=str)
    if not resolved:
        raise ProfileError("at least one local audit image is required")
    if len(resolved) != len(set(resolved)):
        raise ProfileError("audit images contain duplicate paths")
    return resolved


def bind_quality_expectations(
    expectations: QualityExpectations,
    images: Sequence[Path],
) -> dict[str, ImageExpectation]:
    """Bind every private image exactly once and verify its declared content hash."""

    records: list[tuple[Path, str]] = [
        (image, _private_sha256(image, "audit image")) for image in images
    ]
    hashes = [image_hash for _image, image_hash in records]
    if len(hashes) != len(set(hashes)):
        raise ProfileError("audit images contain duplicate content")
    basenames: dict[str, list[tuple[Path, str]]] = {}
    for image, image_hash in records:
        basenames.setdefault(image.name, []).append((image, image_hash))

    bound: dict[str, ImageExpectation] = {}
    for expectation in expectations.images:
        if expectation.basename is None:
            matches = [
                (image, image_hash)
                for image, image_hash in records
                if image_hash == expectation.sha256
            ]
        else:
            matches = basenames.get(expectation.basename, [])
        if len(matches) != 1:
            raise ProfileError(
                "each image expectation must match exactly one audit image"
            )
        _image, actual_sha256 = matches[0]
        if actual_sha256 != expectation.sha256:
            raise ProfileError("audit image SHA-256 does not match its expectation")
        if actual_sha256 in bound:
            raise ProfileError("multiple expectations resolve to the same audit image")
        bound[actual_sha256] = expectation
    if set(bound) != set(hashes):
        raise ProfileError("every audit image must have exactly one expectation")
    return bound


def quality_not_evaluated() -> dict[str, Any]:
    return {
        "evaluated": False,
        "quality_accepted": False,
        "reason": "private expectations manifest not provided",
        "authority": "observation_only",
        "movement_authority": "none",
    }


def evaluate_quality(
    image_audit: dict[str, Any],
    expectations: QualityExpectations,
    bound: dict[str, ImageExpectation],
) -> dict[str, Any]:
    """Score class presence only; this result never authorizes robot movement."""

    observations = image_audit.get("observations")
    if not isinstance(observations, list) or not observations:
        raise ProfileError("image audit has no observations for quality evaluation")
    required = set(expectations.required_classes)
    expected_by_class: dict[str, int] = {
        label: 0 for label in expectations.required_classes
    }
    detected_by_class: dict[str, int] = {
        label: 0 for label in expectations.required_classes
    }
    false_positive_by_class: dict[str, int] = {}
    expected_presence = 0
    true_positive_presence = 0
    predicted_presence = 0
    false_positive_presence = 0
    forbidden_presence = 0
    evaluated_hashes: set[str] = set()
    per_image: list[dict[str, Any]] = []

    for observation in observations:
        if not isinstance(observation, dict):
            raise ProfileError("image audit observation is invalid")
        image_sha256 = observation.get("image_sha256")
        if not _is_sha256(image_sha256) or image_sha256 not in bound:
            raise ProfileError("image audit observation is not bound to expectations")
        if image_sha256 in evaluated_hashes:
            raise ProfileError("image audit contains duplicate observations")
        evaluated_hashes.add(image_sha256)
        expectation = bound[image_sha256]
        raw_detections = observation.get("detections")
        if not isinstance(raw_detections, list):
            raise ProfileError("image audit detections are invalid")
        detected: set[str] = set()
        for detection in raw_detections:
            if not isinstance(detection, dict) or not isinstance(
                detection.get("label"), str
            ):
                raise ProfileError("image audit detection is invalid")
            detected.add(str(detection["label"]))

        expected = set(expectation.expected_classes)
        forbidden = set(expectation.forbidden_classes)
        true_positive = detected & expected
        false_positive = detected - expected
        forbidden_hits = detected & forbidden
        expected_presence += len(expected)
        true_positive_presence += len(true_positive)
        predicted_presence += len(detected)
        false_positive_presence += len(false_positive)
        forbidden_presence += len(forbidden_hits)
        for label in expected:
            expected_by_class[label] = expected_by_class.get(label, 0) + 1
            if label in detected:
                detected_by_class[label] = detected_by_class.get(label, 0) + 1
        for label in false_positive:
            false_positive_by_class[label] = false_positive_by_class.get(label, 0) + 1
        for label in required - expected:
            expected_by_class.setdefault(label, 0)
            detected_by_class.setdefault(label, 0)
        per_image.append(
            {
                "image_ref": f"sha256:{image_sha256[:16]}",
                "expected_count": len(expected),
                "detected_count": len(detected),
                "true_positive_presence": len(true_positive),
                "false_positive_presence": len(false_positive),
                "forbidden_presence": len(forbidden_hits),
            }
        )

    if evaluated_hashes != set(bound):
        raise ProfileError("quality evaluation did not consume every bound image")
    covered_required = {
        label for label in required if expected_by_class.get(label, 0) > 0
    }
    required_class_coverage = len(covered_required) / len(required) if required else 0.0
    presence_recall = (
        true_positive_presence / expected_presence if expected_presence else 0.0
    )
    false_positive_rate = (
        false_positive_presence / predicted_presence if predicted_presence else 0.0
    )
    per_class: dict[str, dict[str, Any]] = {}
    per_class_recall_gate = True
    scored_classes = sorted(set(expected_by_class) | set(false_positive_by_class))
    for label in scored_classes:
        expected_count = expected_by_class.get(label, 0)
        detected_count = detected_by_class.get(label, 0)
        recall = detected_count / expected_count if expected_count else None
        recall_accepted = (
            recall is None or recall >= expectations.thresholds.min_per_class_recall
        )
        required_coverage_accepted = label not in required or recall is not None
        accepted = recall_accepted and required_coverage_accepted
        per_class_recall_gate = per_class_recall_gate and accepted
        per_class[label] = {
            "expected_images": expected_count,
            "detected_images": detected_count,
            "false_positive_images": false_positive_by_class.get(label, 0),
            "presence_recall": round(recall, 6) if recall is not None else None,
            "accepted": accepted,
        }

    gates = {
        "presence_recall": (
            presence_recall >= expectations.thresholds.min_presence_recall
        ),
        "per_class_recall": per_class_recall_gate,
        "required_class_coverage": (
            required_class_coverage
            >= expectations.thresholds.min_required_class_coverage
        ),
        "false_positive_presence": (
            false_positive_presence
            <= expectations.thresholds.max_false_positive_presence
        ),
        "false_positive_rate": (
            false_positive_rate <= expectations.thresholds.max_false_positive_rate
        ),
        "forbidden_presence": forbidden_presence == 0,
    }
    reasons = [name for name, accepted in gates.items() if not accepted]
    quality_accepted = all(gates.values())
    return {
        "evaluated": True,
        "quality_accepted": quality_accepted,
        "authority": "observation_only",
        "movement_authority": "none",
        "manifest": {
            "schema": EXPECTATIONS_SCHEMA,
            "sha256": expectations.manifest_sha256,
            "image_count": len(expectations.images),
        },
        "thresholds": {
            "min_presence_recall": expectations.thresholds.min_presence_recall,
            "min_per_class_recall": expectations.thresholds.min_per_class_recall,
            "min_required_class_coverage": (
                expectations.thresholds.min_required_class_coverage
            ),
            "max_false_positive_presence": (
                expectations.thresholds.max_false_positive_presence
            ),
            "max_false_positive_rate": (
                expectations.thresholds.max_false_positive_rate
            ),
        },
        "metrics": {
            "images": len(observations),
            "required_classes": len(required),
            "covered_required_classes": len(covered_required),
            "required_class_coverage": round(required_class_coverage, 6),
            "expected_presence": expected_presence,
            "true_positive_presence": true_positive_presence,
            "presence_recall": round(presence_recall, 6),
            "predicted_presence": predicted_presence,
            "false_positive_presence": false_positive_presence,
            "false_positive_rate": round(false_positive_rate, 6),
            "forbidden_presence": forbidden_presence,
            "per_class": per_class,
            "per_image": per_image,
        },
        "gates": gates,
        "rejection_reasons": reasons,
    }


def _percentile(values: Sequence[float], percentage: float) -> float:
    if not values:
        raise ProfileError("cannot calculate a percentile without samples")
    ordered = sorted(values)
    rank = (percentage / 100.0) * (len(ordered) - 1)
    lower, upper = int(rank), min(int(rank) + 1, len(ordered) - 1)
    return ordered[lower] + ((rank - lower) * (ordered[upper] - ordered[lower]))


def audit_images(
    weights: Path,
    images: Sequence[Path],
    *,
    device: str,
    image_size: int,
    confidence: float,
    runs: int,
    model_factory: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    if runs <= 0 or image_size <= 0 or not 0.0 <= confidence <= 1.0:
        raise ProfileError("audit runs, image_size, or confidence are invalid")
    if model_factory is None:
        try:
            from ultralytics import YOLO  # type: ignore
        except ImportError as exc:  # pragma: no cover - host dependency
            raise ProfileError(
                "Ultralytics is not installed in this environment"
            ) from exc
        model_factory = YOLO
    with network_blocked():
        model = model_factory(str(weights.resolve()))
    labels = _labels_from_names(model.names)
    options = {
        "device": device,
        "imgsz": image_size,
        "conf": confidence,
        "verbose": False,
    }

    def predict(image: Path) -> Any:
        try:
            with network_blocked():
                return model.predict(source=str(image), **options)
        except ProfileError:
            raise
        except Exception as exc:
            raise ProfileError("private image audit inference failed") from exc

    predict(images[0])
    latencies: list[float] = []
    per_image: list[dict[str, Any]] = []
    for image in images:
        latest: Any = None
        for _ in range(runs):
            started = time.perf_counter()
            batch = predict(image)
            latencies.append((time.perf_counter() - started) * 1000.0)
            latest = batch[0]
        detections: list[dict[str, Any]] = []
        boxes = getattr(latest, "boxes", None)
        if boxes is not None:
            for class_id, score in zip(boxes.cls.tolist(), boxes.conf.tolist()):
                index = int(class_id)
                if 0 <= index < len(labels):
                    detections.append(
                        {"label": labels[index], "confidence": round(float(score), 4)}
                    )
        per_image.append(
            {
                "image_sha256": _private_sha256(image, "audit image"),
                "detections": detections,
            }
        )
    total_seconds = sum(latencies) / 1000.0
    return {
        "image_count": len(images),
        "runs_per_image": runs,
        "inferences": len(latencies),
        "device": device,
        "image_size": image_size,
        "confidence": confidence,
        "latency_ms": {
            "p50": round(_percentile(latencies, 50.0), 3),
            "p95": round(_percentile(latencies, 95.0), 3),
            "mean": round(sum(latencies) / len(latencies), 3),
        },
        "fps": round(len(latencies) / total_seconds, 3) if total_seconds else 0.0,
        "observations": per_image,
    }


def _clean_load(profile_path: Path) -> dict[str, Any]:
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--profile",
        str(profile_path),
        "--internal-clean-load",
    ]
    completed = subprocess.run(
        command,
        cwd=REPO_ROOT,
        env=_offline_environment(),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if completed.returncode != 0:
        raise ProfileError(
            f"clean-process reload failed: {completed.stderr.strip() or completed.stdout.strip()}"
        )
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise ProfileError("clean-process reload did not produce JSON") from exc
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        raise ProfileError("clean-process reload did not validate the profile")
    return payload


def _write_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile",
        type=Path,
        default=REPO_ROOT / "config/perception/yoloe_lab_object_profile.json",
    )
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="Recreate prompted weights from the local source checkpoint.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow --rebuild to replace prepared_weights.",
    )
    parser.add_argument(
        "--images",
        nargs="+",
        default=None,
        help="Optional local image files or directories to audit.",
    )
    parser.add_argument(
        "--expectations",
        type=Path,
        default=None,
        help=(
            "Private JSON expectations manifest. Its path and image paths are "
            "never written to the report."
        ),
    )
    parser.add_argument(
        "--expectations-sha256",
        default=None,
        help="Mandatory trusted SHA-256 when --expectations is used.",
    )
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--confidence", type=float, default=0.25)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument(
        "--internal-clean-load", action="store_true", help=argparse.SUPPRESS
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        profile_path = args.profile.expanduser().resolve()
        profile = load_profile(profile_path)
        source = _resolve_repo_file(REPO_ROOT, profile.source_weights, "source_weights")
        text_encoder = _resolve_repo_file(
            REPO_ROOT, profile.text_encoder, "text_encoder"
        )
        prepared = _resolve_repo_file(
            REPO_ROOT,
            profile.prepared_weights,
            "prepared_weights",
            require_file=not args.rebuild,
        )
        if args.internal_clean_load:
            report = inspect_prepared_model(prepared, profile.prompt_classes)
            print(
                json.dumps(
                    {
                        "schema": SCHEMA,
                        "ok": True,
                        "runtime_valid": True,
                        "quality_accepted": False,
                        "clean_process": True,
                        "model": report,
                    },
                    sort_keys=True,
                )
            )
            return 0
        if args.rebuild:
            if prepared.exists() and not args.overwrite:
                raise ProfileError(
                    "prepared weights already exist; --rebuild requires --overwrite"
                )
            prepared = rebuild_prepared_model(
                source,
                prepared,
                profile.prompt_classes,
                text_encoder=text_encoder,
            )
        model = inspect_prepared_model(prepared, profile.prompt_classes)
        report: dict[str, Any] = {
            "schema": SCHEMA,
            "ok": True,
            "runtime_valid": True,
            "quality_accepted": False,
            "created_at": _utc_now(),
            "offline": {"network_blocked": True, "downloads_allowed": False},
            "profile": {
                "path": str(profile_path),
                "sha256": _sha256(profile_path),
                "profile_id": profile.profile_id,
                "model_variant": profile.model_variant,
                "prompt_classes": list(profile.prompt_classes),
                "canonical_classes": profile.canonical_classes,
                "runtime_constraints": profile.runtime_constraints,
            },
            "source_weights": {
                "path": str(source),
                "bytes": source.stat().st_size,
                "sha256": _sha256(source),
            },
            "text_encoder": {
                "path": str(text_encoder),
                "bytes": text_encoder.stat().st_size,
                "sha256": _sha256(text_encoder),
            },
            "prepared_model": model,
            "clean_process_reload": _clean_load(profile_path),
            "quality": quality_not_evaluated(),
        }
        quality_requested = (
            args.expectations is not None or args.expectations_sha256 is not None
        )
        quality_error: str | None = None
        try:
            if args.expectations is None and args.expectations_sha256 is not None:
                raise ProfileError("--expectations-sha256 requires --expectations")
            if args.expectations is not None:
                if not args.images:
                    raise ProfileError("--expectations requires --images")
                if args.expectations_sha256 is None:
                    raise ProfileError("--expectations requires --expectations-sha256")
                expectations = load_quality_expectations(
                    args.expectations.expanduser().resolve(),
                    args.expectations_sha256,
                    profile.prompt_classes,
                )
                images = _resolve_images(args.images)
                bound = bind_quality_expectations(expectations, images)
                image_audit = audit_images(
                    prepared,
                    images,
                    device=args.device,
                    image_size=args.imgsz,
                    confidence=args.confidence,
                    runs=args.runs,
                )
                report["image_audit"] = image_audit
                report["quality"] = evaluate_quality(image_audit, expectations, bound)
                report["quality_accepted"] = bool(report["quality"]["quality_accepted"])
            elif args.images:
                report["image_audit"] = audit_images(
                    prepared,
                    _resolve_images(args.images),
                    device=args.device,
                    image_size=args.imgsz,
                    confidence=args.confidence,
                    runs=args.runs,
                )
        except (OSError, ProfileError) as exc:
            quality_error = str(exc)
            report["quality"] = {
                "evaluated": False,
                "quality_accepted": False,
                "error": quality_error,
                "authority": "observation_only",
                "movement_authority": "none",
            }
            report["quality_accepted"] = False
        report["ok"] = bool(
            report["runtime_valid"]
            and (not quality_requested or report["quality_accepted"])
        )
        report_path = (
            (
                args.report
                or (REPO_ROOT / "var/perception/yoloe_lab_profile/latest.json")
            )
            .expanduser()
            .resolve()
        )
        _write_atomic(report_path, report)
        print(
            json.dumps(
                {
                    "schema": SCHEMA,
                    "ok": report["ok"],
                    "runtime_valid": True,
                    "quality_accepted": report["quality_accepted"],
                    "report": str(report_path),
                },
                sort_keys=True,
            )
        )
        if quality_error is not None:
            return 2
        if quality_requested and not report["quality_accepted"]:
            return 2
        return 0
    except (OSError, ProfileError) as exc:
        error = {
            "schema": SCHEMA,
            "ok": False,
            "runtime_valid": False,
            "quality_accepted": False,
            "error": str(exc),
        }
        if not args.internal_clean_load:
            report_path = (
                (
                    args.report
                    or (REPO_ROOT / "var/perception/yoloe_lab_profile/latest.json")
                )
                .expanduser()
                .resolve()
            )
            _write_atomic(report_path, error)
        print(json.dumps(error, sort_keys=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
