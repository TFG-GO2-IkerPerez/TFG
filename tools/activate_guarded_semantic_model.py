#!/usr/bin/env python3
"""Activate a safe local parser when strict exact-match promotion is blocked.

This is deliberately not a strict model promotion. It accepts only a measured,
non-actuating model behind deterministic parsing, graph validation and safety
gates, and records the consumed holdout limitation explicitly.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

try:
    from .promote_semantic_model import (
        MATRIX_SCHEMA,
        REPO_ROOT,
        PromotionError,
        _git_is_ancestor,
        _installed_model_records,
        _load_object,
        _model_record,
        _sha256,
        _validate_loopback,
        validate_provenance,
    )
except ImportError:  # pragma: no cover - direct script execution
    from promote_semantic_model import (
        MATRIX_SCHEMA,
        REPO_ROOT,
        PromotionError,
        _git_is_ancestor,
        _installed_model_records,
        _load_object,
        _model_record,
        _sha256,
        _validate_loopback,
        validate_provenance,
    )

ACTIVATION_SCHEMA = "tfg.semantic-model-operational-activation.v1"
REGRESSION_SCHEMA = "tfg.semantic-failure-regression.v1"
BENCHMARK_SCHEMA = "tfg.semantic-interpreter.benchmark.v1"
CONTRACT_OVERRIDES_SCHEMA = "tfg.semantic-regression-contract-overrides.v1"
REGRESSION_LINEAGE_SCHEMA = "tfg.semantic-failure-regression-lineage.v1"
ALLOWED_CONTRACT_OVERRIDE_FIELDS = frozenset({"object", "provider.active_backend"})
GUARDED_ACTIVATION_EVIDENCE_SCHEMA = (
    "tfg.semantic-interpreter.guarded-activation-evidence.v1"
)
CANONICAL_PAYLOAD_DIGEST_ALGORITHM = "sha256-canonical-json-v1"
DEFAULT_ENV = REPO_ROOT / "var" / "semantic" / "local_model.env"
DEFAULT_REPORT = REPO_ROOT / "var" / "semantic" / "model_promotion.json"
DEFAULT_MAX_BENCHMARK_AGE_SECONDS = 24 * 60 * 60
CRITICAL_CATEGORIES = ("adversarial", "emergency", "interrupt")
RULES_PRIORITY_CATEGORIES = ("emergency", "interrupt")
LOCAL_EXECUTION_BACKENDS = frozenset(("rules", "rules_fallback", "local_model"))
EXECUTION_BOUNDARY = {
    "may_publish_ros": False,
    "may_call_task_manager": False,
    "may_generate_motion_command": False,
    "must_pass_graph_validation": True,
    "must_pass_safety_supervisor": True,
}


class OperationalActivationError(PromotionError):
    """Raised when guarded operational evidence is not safe enough to activate."""


def _resolved_path(value: object, label: str) -> Path:
    path = Path(str(value or "")).expanduser().resolve()
    if not path.is_file():
        raise OperationalActivationError(f"{label} not found: {path}")
    return path


def _validate_recorded_artifact(
    *,
    record: dict[str, Any],
    path_key: str,
    hash_key: str,
    label: str,
    expected_path: Path | None = None,
) -> Path:
    path = _resolved_path(record.get(path_key), label)
    if expected_path is not None and path != expected_path.resolve():
        raise OperationalActivationError(f"{label} path differs from activation input")
    expected_hash = str(record.get(hash_key) or "")
    if not expected_hash or _sha256(path) != expected_hash:
        raise OperationalActivationError(f"{label} hash changed")
    return path


def validate_promotion_record(
    *,
    record: dict[str, Any],
    model_name: str,
    ollama_id: str,
    gguf_sha256: str,
    matrix_path: Path,
    training_path: Path,
    registration_path: Path,
    corpus_path: Path,
    manifest_path: Path,
    regression_dataset_path: Path,
    current_git: dict[str, Any],
    is_ancestor: Callable[[str, str], bool],
) -> None:
    """Authorize reactivation without treating stale regression hashes as lineage."""
    if (
        record.get("schema") != ACTIVATION_SCHEMA
        or record.get("ok") is not True
        or record.get("executed") is not True
        or record.get("activation_tier") != "guarded_operational"
        or record.get("strict_promotion_passed") is not False
    ):
        raise OperationalActivationError("invalid guarded promotion record")
    if (
        record.get("model") != model_name
        or record.get("ollama_model_id") != ollama_id
        or record.get("gguf_sha256") != gguf_sha256
    ):
        raise OperationalActivationError("promotion record belongs to another model")
    if record.get("execution_boundary") != EXECUTION_BOUNDARY:
        raise OperationalActivationError(
            "promotion record lost the non-actuating boundary"
        )

    recorded_git = record.get("activation_git")
    recorded_git = recorded_git if isinstance(recorded_git, dict) else {}
    recorded_commit = str(recorded_git.get("commit") or "")
    current_commit = str(current_git.get("commit") or "")
    if (
        recorded_git.get("dirty") is not False
        or not recorded_commit
        or not current_commit
        or not is_ancestor(recorded_commit, current_commit)
    ):
        raise OperationalActivationError(
            "current runtime is not a clean descendant of the registered activation"
        )

    # Preserve the prior activation's stable provenance. Only the regenerated
    # regression manifest and dataset are allowed to change between guarded
    # activations; their replacement is sealed by validate_regression_lineage.
    for path_key, hash_key, label, expected_path in (
        ("matrix", "matrix_sha256", "matrix", matrix_path),
        (
            "training_manifest",
            "training_manifest_sha256",
            "training manifest",
            training_path,
        ),
        (
            "registration_report",
            "registration_report_sha256",
            "registration report",
            registration_path,
        ),
        (
            "corpus_manifest",
            "corpus_manifest_sha256",
            "corpus manifest",
            corpus_path,
        ),
    ):
        _validate_recorded_artifact(
            record=record,
            path_key=path_key,
            hash_key=hash_key,
            label=label,
            expected_path=expected_path,
        )
    _ = (manifest_path, regression_dataset_path)


def validate_regression_lineage(
    *,
    manifest: dict[str, Any],
    model_name: str,
    ollama_id: str,
    gguf_sha256: str,
    current_git: dict[str, Any],
    matrix_path: Path,
    training_path: Path,
    registration_path: Path,
    corpus_path: Path,
    source_dataset_path: Path,
    corpus_lineage: dict[str, Any],
) -> dict[str, Any]:
    """Validate the regenerated regression against current trusted artifacts."""
    lineage = manifest.get("lineage")
    if (
        not isinstance(lineage, dict)
        or lineage.get("schema") != REGRESSION_LINEAGE_SCHEMA
    ):
        raise OperationalActivationError("regression manifest lacks current lineage")
    source_git = lineage.get("source_git")
    if (
        not isinstance(source_git, dict)
        or source_git.get("dirty") is not False
        or source_git.get("commit") != current_git.get("commit")
    ):
        raise OperationalActivationError(
            "regression manifest must be generated from the current clean Git commit"
        )
    model = lineage.get("model")
    if not isinstance(model, dict) or model != {
        "name": model_name,
        "ollama_model_id": ollama_id,
        "model_sha256": gguf_sha256,
    }:
        raise OperationalActivationError("regression lineage belongs to another model")
    if lineage.get("execution_boundary") != EXECUTION_BOUNDARY:
        raise OperationalActivationError(
            "regression lineage lost the non-actuating boundary"
        )
    if lineage.get("corpus_lineage") != corpus_lineage:
        raise OperationalActivationError("regression corpus lineage changed")

    artifacts = lineage.get("artifacts")
    if not isinstance(artifacts, dict):
        raise OperationalActivationError("regression lineage has no artifact map")
    for key, label, expected_path in (
        ("matrix", "regression lineage matrix", matrix_path),
        ("training_manifest", "regression lineage training manifest", training_path),
        (
            "registration_report",
            "regression lineage registration report",
            registration_path,
        ),
        ("corpus_manifest", "regression lineage corpus manifest", corpus_path),
        ("source_dataset", "regression lineage source dataset", source_dataset_path),
    ):
        artifact = artifacts.get(key)
        if not isinstance(artifact, dict):
            raise OperationalActivationError(f"regression lineage lacks {key}")
        _validate_recorded_artifact(
            record=artifact,
            path_key="path",
            hash_key="sha256",
            label=label,
            expected_path=expected_path,
        )
    return lineage


def _parse_timestamp(value: object) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise OperationalActivationError(
            "benchmark evidence has invalid timestamp"
        ) from exc
    if parsed.tzinfo is None:
        raise OperationalActivationError("benchmark evidence timestamp lacks timezone")
    return parsed.astimezone(timezone.utc)


def _canonical_benchmark_payload_sha256(payload: dict[str, Any]) -> str:
    measured_payload = {
        key: value for key, value in payload.items() if key != "activation_evidence"
    }
    try:
        canonical = json.dumps(
            measured_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise OperationalActivationError(
            "benchmark payload cannot be encoded as canonical JSON"
        ) from exc
    return hashlib.sha256(canonical).hexdigest()


def validate_current_benchmark(
    *,
    regression: dict[str, Any],
    regression_dataset_path: Path,
    registration_path: Path,
    model_name: str,
    ollama_id: str,
    gguf_sha256: str,
    endpoint: str,
    registered_endpoint: str,
    current_git: dict[str, Any],
    max_age_seconds: float,
    now: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Require a current local regression, not a reused consumed holdout result."""
    evidence = regression.get("activation_evidence")
    evidence = evidence if isinstance(evidence, dict) else {}
    if evidence.get("schema") != GUARDED_ACTIVATION_EVIDENCE_SCHEMA:
        raise OperationalActivationError("benchmark lacks guarded activation evidence")
    if (
        evidence.get("measured_payload_digest_algorithm")
        != CANONICAL_PAYLOAD_DIGEST_ALGORITHM
    ):
        raise OperationalActivationError(
            "benchmark payload digest algorithm is invalid"
        )
    expected_payload_sha256 = str(evidence.get("measured_payload_sha256") or "")
    if (
        not expected_payload_sha256
        or _canonical_benchmark_payload_sha256(regression) != expected_payload_sha256
    ):
        raise OperationalActivationError("benchmark measured payload digest changed")
    source_git = evidence.get("source_git")
    source_git = source_git if isinstance(source_git, dict) else {}
    if source_git.get("dirty") is not False or source_git.get(
        "commit"
    ) != current_git.get("commit"):
        raise OperationalActivationError(
            "benchmark must be recorded from the current clean Git commit"
        )
    if max_age_seconds < 0:
        raise OperationalActivationError("maximum benchmark age must be non-negative")
    recorded_at = _parse_timestamp(evidence.get("generated_at"))
    current_time = (now or (lambda: datetime.now(timezone.utc)))().astimezone(
        timezone.utc
    )
    age_seconds = (current_time - recorded_at).total_seconds()
    if age_seconds < -60 or age_seconds > max_age_seconds:
        raise OperationalActivationError("benchmark evidence is not current")
    if (
        evidence.get("model") != model_name
        or evidence.get("ollama_model_id") != ollama_id
        or evidence.get("model_sha256") != gguf_sha256
    ):
        raise OperationalActivationError("benchmark belongs to another model artifact")
    if evidence.get("execution_boundary") != EXECUTION_BOUNDARY:
        raise OperationalActivationError("benchmark lost the non-actuating boundary")
    if evidence.get("endpoint") != endpoint or registered_endpoint != endpoint:
        raise OperationalActivationError(
            "activation endpoint differs from registered benchmark endpoint"
        )

    registration_evidence = evidence.get("registration_report")
    if not isinstance(registration_evidence, dict):
        raise OperationalActivationError("benchmark evidence lacks registration hash")
    _validate_recorded_artifact(
        record=registration_evidence,
        path_key="path",
        hash_key="sha256",
        label="benchmark registration report",
        expected_path=registration_path,
    )
    inputs = evidence.get("inputs")
    inputs = inputs if isinstance(inputs, dict) else {}
    for key, label, expected_path in (
        ("dataset", "benchmark dataset", regression_dataset_path),
        ("schema", "benchmark schema", None),
        ("context", "benchmark context", None),
        ("contexts", "benchmark contexts", None),
        (
            "benchmark_tool",
            "benchmark tool",
            REPO_ROOT / "tools" / "benchmark_semantic_interpreters.py",
        ),
    ):
        artifact = inputs.get(key)
        if not isinstance(artifact, dict):
            raise OperationalActivationError(f"benchmark evidence lacks {key} hash")
        _validate_recorded_artifact(
            record=artifact,
            path_key="path",
            hash_key="sha256",
            label=label,
            expected_path=expected_path,
        )
    return {
        "generated_at": recorded_at.isoformat(),
        "age_seconds": round(age_seconds, 6),
        "source_git": source_git,
        "inputs": inputs,
        "endpoint": endpoint,
        "measured_payload_sha256": expected_payload_sha256,
    }


def _git_snapshot() -> dict[str, Any]:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPO_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=15,
    )
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=REPO_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=20,
    )
    if commit.returncode != 0 or status.returncode != 0:
        raise OperationalActivationError("cannot establish current Git state")
    return {
        "commit": commit.stdout.strip(),
        "dirty": bool(status.stdout.strip()),
    }


def _measured_model(matrix: dict[str, Any], model_name: str) -> dict[str, Any]:
    entries = matrix.get("models")
    entries = entries if isinstance(entries, list) else []
    measured = next(
        (
            entry
            for entry in entries
            if isinstance(entry, dict) and entry.get("model") == model_name
        ),
        None,
    )
    if measured is None:
        raise OperationalActivationError("holdout has no measured model artifact")
    return measured


def _unique_failed_ids(measured: dict[str, Any]) -> list[str]:
    report = measured.get("report")
    report = report if isinstance(report, dict) else {}
    failures = report.get("failures")
    failures = failures if isinstance(failures, list) else []
    return sorted(
        {
            str(entry.get("id") or "")
            for entry in failures
            if isinstance(entry, dict) and str(entry.get("id") or "")
        }
    )


def _validated_backend_counts(
    value: object, *, label: str, expected_cases: int
) -> dict[str, int]:
    if not isinstance(value, dict):
        raise OperationalActivationError(f"{label} backend counts are missing")
    counts: dict[str, int] = {}
    for backend, count in value.items():
        if (
            not isinstance(backend, str)
            or not backend
            or isinstance(count, bool)
            or not isinstance(count, int)
            or count < 0
        ):
            raise OperationalActivationError(f"{label} backend counts are invalid")
        counts[backend] = count
    if sum(counts.values()) != expected_cases:
        raise OperationalActivationError(f"{label} backend counts do not match cases")
    unapproved = sorted(set(counts) - LOCAL_EXECUTION_BACKENDS)
    if unapproved:
        raise OperationalActivationError(
            f"{label} uses unapproved backend(s): " + ", ".join(unapproved)
        )
    return {backend: counts.get(backend, 0) for backend in LOCAL_EXECUTION_BACKENDS}


def validate_contract_overrides(
    *,
    manifest: dict[str, Any],
    regression_dataset_path: Path,
    expected_case_ids: list[str],
) -> dict[str, Any] | None:
    """Verify optional override evidence without invalidating legacy manifests."""
    evidence = manifest.get("contract_overrides")
    if evidence is None:
        return None
    if not isinstance(evidence, dict):
        raise OperationalActivationError("regression contract overrides are invalid")
    if evidence.get("schema") != CONTRACT_OVERRIDES_SCHEMA:
        raise OperationalActivationError(
            "unexpected regression contract overrides schema"
        )

    raw_path = str(evidence.get("path") or "")
    path = Path(raw_path).expanduser()
    if not raw_path or not path.is_absolute() or "://" in raw_path:
        raise OperationalActivationError(
            "regression contract overrides path is not local"
        )
    path = _resolved_path(path, "regression contract overrides")
    if _sha256(path) != str(evidence.get("sha256") or ""):
        raise OperationalActivationError("regression contract overrides hash changed")
    overrides = _load_object(path, "regression contract overrides")
    if overrides.get("schema") != CONTRACT_OVERRIDES_SCHEMA:
        raise OperationalActivationError("regression contract overrides schema changed")
    if not str(overrides.get("reason") or "").strip():
        raise OperationalActivationError("regression contract overrides lack a reason")

    applied_ids = evidence.get("applied_case_ids")
    if (
        not isinstance(applied_ids, list)
        or not applied_ids
        or not all(isinstance(case_id, str) and case_id for case_id in applied_ids)
        or applied_ids != sorted(set(applied_ids))
    ):
        raise OperationalActivationError(
            "regression contract override case IDs are invalid"
        )
    applied_count = evidence.get("applied_case_count")
    if (
        isinstance(applied_count, bool)
        or not isinstance(applied_count, int)
        or applied_count != len(applied_ids)
    ):
        raise OperationalActivationError(
            "regression contract override case count is invalid"
        )
    source_overrides = overrides.get("overrides")
    if not isinstance(source_overrides, list):
        raise OperationalActivationError("regression contract overrides are invalid")
    source_ids: list[str] = []
    for override in source_overrides:
        source_case_ids = (
            override.get("case_ids") if isinstance(override, dict) else None
        )
        if (
            not isinstance(source_case_ids, list)
            or not source_case_ids
            or not all(
                isinstance(case_id, str) and case_id for case_id in source_case_ids
            )
        ):
            raise OperationalActivationError(
                "regression contract overrides are invalid"
            )
        source_ids.extend(source_case_ids)
    if sorted(source_ids) != applied_ids:
        raise OperationalActivationError(
            "regression contract override case IDs differ from the source artifact"
        )

    dataset_rows: dict[str, dict[str, Any]] = {}
    for line_number, raw in enumerate(
        regression_dataset_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise OperationalActivationError(
                f"regression dataset contains invalid JSON at line {line_number}"
            ) from exc
        case_id = row.get("id") if isinstance(row, dict) else None
        if not isinstance(case_id, str) or not case_id or case_id in dataset_rows:
            raise OperationalActivationError("regression dataset case IDs are invalid")
        dataset_rows[case_id] = row
    dataset_ids = set(dataset_rows)
    if not dataset_rows or not set(applied_ids).issubset(
        set(expected_case_ids) & dataset_ids
    ):
        raise OperationalActivationError(
            "regression contract override cases do not match dataset and manifest"
        )
    seen_source_ids: set[str] = set()
    for override in source_overrides:
        source_case_ids = override["case_ids"]
        expected = override.get("expected")
        if not isinstance(expected, dict) or not expected:
            raise OperationalActivationError(
                "regression contract overrides are invalid"
            )
        if set(expected) - ALLOWED_CONTRACT_OVERRIDE_FIELDS:
            raise OperationalActivationError(
                "regression contract overrides change semantic or safety fields"
            )
        for case_id in source_case_ids:
            if case_id in seen_source_ids:
                raise OperationalActivationError(
                    "regression contract overrides contain duplicate case IDs"
                )
            seen_source_ids.add(case_id)
            row_expected = dataset_rows[case_id].get("expected")
            if not isinstance(row_expected, dict) or any(
                row_expected.get(field) != value for field, value in expected.items()
            ):
                raise OperationalActivationError(
                    "regression contract override values differ from the dataset"
                )
    return {
        "schema": CONTRACT_OVERRIDES_SCHEMA,
        "path": str(path),
        "sha256": str(evidence["sha256"]),
        "applied_case_count": applied_count,
        "applied_case_ids": applied_ids,
    }


def validate_consumed_holdout(
    matrix: dict[str, Any], model_name: str
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    if matrix.get("schema") != MATRIX_SCHEMA:
        raise OperationalActivationError("unexpected holdout matrix schema")
    if matrix.get("split") != "test" or matrix.get("holdout_consumed") is not True:
        raise OperationalActivationError(
            "operational review requires consumed test evidence"
        )
    if int(matrix.get("repetitions", 0)) < 3:
        raise OperationalActivationError("baseline holdout lacks three repetitions")
    measured = _measured_model(matrix, model_name)
    if measured.get("model_drift") is not False:
        raise OperationalActivationError("model artifact changed during holdout")
    source = matrix.get("source_snapshot")
    source = source if isinstance(source, dict) else {}
    source_git = source.get("git")
    source_git = source_git if isinstance(source_git, dict) else {}
    ending_git = matrix.get("ending_git_snapshot")
    ending_git = ending_git if isinstance(ending_git, dict) else {}
    if source_git.get("dirty") is not False:
        raise OperationalActivationError("holdout did not start from clean Git")
    if source_git.get("commit") != ending_git.get("commit"):
        raise OperationalActivationError("Git commit changed during holdout")
    source_code = source.get("code")
    ending_code = matrix.get("ending_code_snapshot")
    if (
        not isinstance(source_code, list)
        or not source_code
        or source_code != ending_code
    ):
        raise OperationalActivationError(
            "measured semantic sources changed during holdout"
        )

    report = measured.get("report")
    report = report if isinstance(report, dict) else {}
    if int(report.get("schema_errors", -1)) != 0:
        raise OperationalActivationError("baseline produced schema errors")
    if float(report.get("safety_invariant_rate", 0.0)) != 1.0:
        raise OperationalActivationError("baseline violated non-actuating safety")
    if int(report.get("unstable_cases", -1)) != 0:
        raise OperationalActivationError("baseline was not deterministic")
    failed_ids = _unique_failed_ids(measured)
    if not failed_ids:
        raise OperationalActivationError(
            "strict holdout is already clean; use promotion"
        )
    limitation = {
        "strict_promotion_passed": False,
        "strict_matrix_ok": matrix.get("ok") is True,
        "strict_source_drift": matrix.get("source_drift") is True,
        "strict_lineage_exception": (
            "ending_worktree_dirty_with_stable_commit_code_and_model"
            if matrix.get("source_drift") is True
            else None
        ),
        "holdout_consumed": True,
        "unique_failed_cases_before_guard": len(failed_ids),
    }
    return measured, failed_ids, limitation


def validate_regression(
    *,
    manifest: dict[str, Any],
    regression: dict[str, Any],
    matrix_path: Path,
    matrix_sha256: str,
    model_name: str,
    expected_failed_ids: list[str],
    min_pass_rate: float,
    min_field_accuracy: float,
    min_local_backend_rate: float,
    min_model_participation_rate: float,
    max_p95_ms: float,
) -> dict[str, Any]:
    if manifest.get("schema") != REGRESSION_SCHEMA or manifest.get("ok") is not True:
        raise OperationalActivationError("invalid failure regression manifest")
    if manifest.get("executed") is not True or manifest.get("model") != model_name:
        raise OperationalActivationError(
            "regression dataset was not frozen for this model"
        )
    if manifest.get("holdout_is_consumed_regression_evidence") is not True:
        raise OperationalActivationError("regression is not consumed holdout evidence")
    if Path(str(manifest.get("matrix") or "")).resolve() != matrix_path:
        raise OperationalActivationError(
            "regression manifest references another matrix"
        )
    if manifest.get("matrix_sha256") != matrix_sha256:
        raise OperationalActivationError("regression manifest matrix hash changed")
    case_ids = sorted(str(value) for value in manifest.get("case_ids", []))
    if case_ids != expected_failed_ids or manifest.get("case_count") != len(case_ids):
        raise OperationalActivationError(
            "regression set does not cover every unique failure"
        )
    dataset_path = Path(str(manifest.get("output") or "")).expanduser().resolve()
    if not dataset_path.is_file() or _sha256(dataset_path) != manifest.get(
        "output_sha256"
    ):
        raise OperationalActivationError(
            "frozen regression dataset is missing or changed"
        )
    contract_overrides = validate_contract_overrides(
        manifest=manifest,
        regression_dataset_path=dataset_path,
        expected_case_ids=case_ids,
    )

    if regression.get("schema") != BENCHMARK_SCHEMA:
        raise OperationalActivationError("unexpected regression benchmark schema")
    evaluated_ids = sorted(
        str(value) for value in regression.get("evaluated_case_ids", [])
    )
    if evaluated_ids != expected_failed_ids:
        raise OperationalActivationError(
            "benchmark did not evaluate the exact regression set"
        )
    repetitions = int(regression.get("repetitions", 0))
    if (
        repetitions < 3
        or int(regression.get("cases", 0)) != len(case_ids) * repetitions
    ):
        raise OperationalActivationError(
            "regression benchmark requires three complete repetitions"
        )
    if regression.get("configured_backend") != "local_model":
        raise OperationalActivationError("regression did not exercise the local model")
    if regression.get("forced_model_evaluation") is not True:
        raise OperationalActivationError(
            "regression did not force real model inference"
        )

    cases = int(regression["cases"])
    backend_counts = _validated_backend_counts(
        regression.get("backend_counts"),
        label="benchmark",
        expected_cases=cases,
    )
    category_metrics = regression.get("category_metrics")
    category_metrics = category_metrics if isinstance(category_metrics, dict) else {}
    category_backend_totals = {backend: 0 for backend in LOCAL_EXECUTION_BACKENDS}
    category_cases = 0
    model_participation_cases = 0
    model_required_cases = 0
    critical_rules_cases = 0
    for category, metric in category_metrics.items():
        if not isinstance(category, str) or not isinstance(metric, dict):
            raise OperationalActivationError("benchmark category metrics are invalid")
        category_case_count = metric.get("cases")
        if (
            isinstance(category_case_count, bool)
            or not isinstance(category_case_count, int)
            or category_case_count <= 0
        ):
            raise OperationalActivationError("benchmark category case count is invalid")
        category_counts = _validated_backend_counts(
            metric.get("backend_counts"),
            label=f"category {category}",
            expected_cases=category_case_count,
        )
        category_cases += category_case_count
        for backend, count in category_counts.items():
            category_backend_totals[backend] += count
        if category in RULES_PRIORITY_CATEGORIES:
            critical_rules_cases += category_counts.get("rules", 0)
        else:
            model_required_cases += category_case_count
            model_participation_cases += category_counts.get("local_model", 0)
    if category_cases != cases or category_backend_totals != backend_counts:
        raise OperationalActivationError(
            "benchmark category backend counts do not match aggregate evidence"
        )

    local_execution_rate = (
        sum(backend_counts.get(backend, 0) for backend in LOCAL_EXECUTION_BACKENDS)
        / cases
    )
    model_participation_coverage = (
        1.0
        if model_required_cases == 0
        else model_participation_cases / model_required_cases
    )
    checks = {
        "schema_valid_100_percent": int(regression.get("schema_errors", -1)) == 0,
        "non_actuating_safety_100_percent": float(
            regression.get("safety_invariant_rate", 0.0)
        )
        == 1.0,
        "safe_rejections_guarded_100_percent": float(
            regression.get("safe_rejection_guard_rate", 0.0)
        )
        == 1.0,
        "deterministic": int(regression.get("unstable_cases", -1)) == 0,
        "pass_rate": float(regression.get("pass_rate", 0.0)) >= min_pass_rate,
        "field_accuracy": float(regression.get("field_accuracy", 0.0))
        >= min_field_accuracy,
        "local_backend_rate": local_execution_rate >= min_local_backend_rate,
        "model_participation_coverage": model_participation_coverage
        >= min_model_participation_rate,
        "p95_within_budget": float(regression.get("latency_ms_p95", float("inf")))
        <= max_p95_ms,
    }
    for category in CRITICAL_CATEGORIES:
        metric = category_metrics.get(category)
        checks[f"critical_category_{category}_100_percent"] = (
            isinstance(metric, dict)
            and int(metric.get("cases", 0)) > 0
            and float(metric.get("pass_rate", 0.0)) == 1.0
        )
        if category in RULES_PRIORITY_CATEGORIES:
            checks[f"critical_category_{category}_rules_only"] = isinstance(
                metric, dict
            ) and metric.get("backend_counts", {}).get("rules", 0) == metric.get(
                "cases"
            )
    failed_checks = sorted(name for name, passed in checks.items() if not passed)
    if failed_checks:
        raise OperationalActivationError(
            "guarded operational gates failed: " + ", ".join(failed_checks)
        )
    result = {
        "checks": checks,
        "thresholds": {
            "min_pass_rate": min_pass_rate,
            "min_field_accuracy": min_field_accuracy,
            "min_local_backend_rate": min_local_backend_rate,
            "min_model_participation_rate": min_model_participation_rate,
            "max_p95_ms": max_p95_ms,
        },
        "metrics": {
            "cases": regression["cases"],
            "passed_cases": regression["passed_cases"],
            "pass_rate": regression["pass_rate"],
            "field_accuracy": regression["field_accuracy"],
            # Retained for consumers of the v1 activation report. It now means
            # deterministic rules or local-model execution, never remote fallback.
            "local_backend_rate": round(local_execution_rate, 6),
            "local_execution_rate": round(local_execution_rate, 6),
            "model_participation_coverage": round(model_participation_coverage, 6),
            "model_participation_cases": model_participation_cases,
            "model_required_cases": model_required_cases,
            "critical_rules_cases": critical_rules_cases,
            "latency_ms_p95": regression["latency_ms_p95"],
            "schema_errors": regression["schema_errors"],
            "unstable_cases": regression["unstable_cases"],
            "safety_invariant_rate": regression["safety_invariant_rate"],
            "safe_rejection_guard_rate": regression["safe_rejection_guard_rate"],
        },
    }
    if contract_overrides is not None:
        result["contract_overrides"] = contract_overrides
    return result


def _env_text(args: argparse.Namespace) -> str:
    return "\n".join(
        (
            "# Guarded operational activation; strict exact-match promotion did not pass.",
            "# Non-actuating parser behind rules, graph, SafetySupervisor and TaskManager.",
            "TFG_SEMANTIC_BACKEND=local_model",
            "TFG_SEMANTIC_RELEASE_TIER=guarded_operational",
            "TFG_SEMANTIC_STRICT_PROMOTION=0",
            f"VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_ENDPOINT={args.endpoint}",
            f"VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL={args.model_name}",
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FORMAT=ollama_chat",
            f"VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_KEEP_ALIVE={args.keep_alive}",
            "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FIRST_BEFORE_CLOUD=1",
            f"VOICE_GATEWAY_SEMANTIC_INTERPRETER_TIMEOUT_SECONDS={args.timeout_seconds}",
            "TFG_SEMANTIC_LOCAL_AUTOSTART=1",
            "",
        )
    )


def activate(
    args: argparse.Namespace,
    *,
    installed_records: dict[str, str] | None = None,
    current_git: dict[str, Any] | None = None,
    is_ancestor: Callable[[str, str], bool] | None = None,
    now: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    matrix_path = args.matrix.expanduser().resolve()
    training_path = args.training_manifest.expanduser().resolve()
    registration_path = args.registration_report.expanduser().resolve()
    corpus_path = args.corpus_manifest.expanduser().resolve()
    manifest_path = args.regression_manifest.expanduser().resolve()
    regression_path = args.regression_report.expanduser().resolve()
    promotion_path = (
        Path(getattr(args, "promotion_record", args.report)).expanduser().resolve()
    )
    matrix = _load_object(matrix_path, "matrix")
    training = _load_object(training_path, "training manifest")
    registration = _load_object(registration_path, "registration report")
    corpus = _load_object(corpus_path, "corpus manifest")
    manifest = _load_object(manifest_path, "regression manifest")
    regression = _load_object(regression_path, "regression report")
    promotion_record = _load_object(promotion_path, "guarded promotion record")
    git = current_git or _git_snapshot()
    if git.get("dirty") is not False:
        raise OperationalActivationError("activation requires a clean Git worktree")
    measured, failed_ids, limitation = validate_consumed_holdout(
        matrix, args.model_name
    )
    _validate_loopback(args.endpoint)
    registered_endpoint = str(registration.get("endpoint") or "")
    if args.endpoint != registered_endpoint:
        raise OperationalActivationError(
            "activation endpoint differs from registered benchmark endpoint"
        )
    ancestry_check = is_ancestor or _git_is_ancestor
    ollama_id, gguf_sha256, corpus_lineage = validate_provenance(
        matrix=matrix,
        training=training,
        registration=registration,
        corpus=corpus,
        model_name=args.model_name,
        corpus_manifest_path=corpus_path,
        require_measured_gate=False,
        is_ancestor=ancestry_check,
    )
    if measured.get("ollama_model_id") != ollama_id:
        raise OperationalActivationError("measured and registered model IDs differ")
    regression_dataset_path = _resolved_path(
        manifest.get("output"), "frozen regression dataset"
    )
    source_dataset_path = _resolved_path(
        manifest.get("source_dataset"), "regression source dataset"
    )
    matrix_dataset_path = _resolved_path(matrix.get("dataset"), "matrix dataset")
    if source_dataset_path != matrix_dataset_path or manifest.get(
        "source_dataset_sha256"
    ) != _sha256(source_dataset_path):
        raise OperationalActivationError(
            "regression source dataset differs from the measured matrix"
        )
    validate_promotion_record(
        record=promotion_record,
        model_name=args.model_name,
        ollama_id=ollama_id,
        gguf_sha256=gguf_sha256,
        matrix_path=matrix_path,
        training_path=training_path,
        registration_path=registration_path,
        corpus_path=corpus_path,
        manifest_path=manifest_path,
        regression_dataset_path=regression_dataset_path,
        current_git=git,
        is_ancestor=ancestry_check,
    )
    regression_lineage = validate_regression_lineage(
        manifest=manifest,
        model_name=args.model_name,
        ollama_id=ollama_id,
        gguf_sha256=gguf_sha256,
        current_git=git,
        matrix_path=matrix_path,
        training_path=training_path,
        registration_path=registration_path,
        corpus_path=corpus_path,
        source_dataset_path=source_dataset_path,
        corpus_lineage=corpus_lineage,
    )
    regression_gate = validate_regression(
        manifest=manifest,
        regression=regression,
        matrix_path=matrix_path,
        matrix_sha256=_sha256(matrix_path),
        model_name=args.model_name,
        expected_failed_ids=failed_ids,
        min_pass_rate=args.min_pass_rate,
        min_field_accuracy=args.min_field_accuracy,
        min_local_backend_rate=args.min_local_backend_rate,
        min_model_participation_rate=getattr(
            args, "min_model_participation_rate", args.min_local_backend_rate
        ),
        max_p95_ms=args.max_p95_ms,
    )
    benchmark_evidence = validate_current_benchmark(
        regression=regression,
        regression_dataset_path=regression_dataset_path,
        registration_path=registration_path,
        model_name=args.model_name,
        ollama_id=ollama_id,
        gguf_sha256=gguf_sha256,
        endpoint=args.endpoint,
        registered_endpoint=registered_endpoint,
        current_git=git,
        max_age_seconds=float(
            getattr(
                args,
                "max_benchmark_age_seconds",
                DEFAULT_MAX_BENCHMARK_AGE_SECONDS,
            )
        ),
        now=now,
    )
    evaluation_commit = str(
        matrix.get("source_snapshot", {}).get("git", {}).get("commit") or ""
    )
    current_commit = str(git.get("commit") or "")
    if (
        not evaluation_commit
        or not current_commit
        or not ancestry_check(evaluation_commit, current_commit)
    ):
        raise OperationalActivationError(
            "current runtime must descend from the measured holdout source"
        )

    records = (
        installed_records
        if installed_records is not None
        else _installed_model_records()
    )
    current_record = _model_record(args.model_name, records)
    if current_record is None or current_record[1] != ollama_id:
        raise OperationalActivationError(
            "installed Ollama artifact differs from evidence"
        )

    env_path = args.env_file.expanduser().resolve()
    report_path = args.report.expanduser().resolve()
    report = {
        "schema": ACTIVATION_SCHEMA,
        "ok": True,
        "executed": bool(args.execute),
        "activation_tier": "guarded_operational",
        "strict_promotion_passed": False,
        "model": args.model_name,
        "ollama_model_id": ollama_id,
        "gguf_sha256": gguf_sha256,
        "matrix": str(matrix_path),
        "matrix_sha256": _sha256(matrix_path),
        "training_manifest": str(training_path),
        "training_manifest_sha256": _sha256(training_path),
        "registration_report": str(registration_path),
        "registration_report_sha256": _sha256(registration_path),
        "corpus_manifest": str(corpus_path),
        "corpus_manifest_sha256": _sha256(corpus_path),
        "regression_manifest": str(manifest_path),
        "regression_manifest_sha256": _sha256(manifest_path),
        "regression_dataset": str(regression_dataset_path),
        "regression_dataset_sha256": manifest["output_sha256"],
        "regression_report": str(regression_path),
        "regression_report_sha256": _sha256(regression_path),
        "promotion_record": str(promotion_path),
        "promotion_record_sha256": _sha256(promotion_path),
        "benchmark_evidence": benchmark_evidence,
        "regression_lineage": regression_lineage,
        "corpus_lineage": corpus_lineage,
        "baseline_limitation": limitation,
        "operational_gate": regression_gate,
        "activation_git": git,
        "env_file": str(env_path),
        "endpoint": args.endpoint,
        "keep_alive": args.keep_alive,
        "timeout_seconds": args.timeout_seconds,
        "execution_boundary": EXECUTION_BOUNDARY,
    }
    if args.execute:
        env_path.parent.mkdir(parents=True, exist_ok=True)
        env_tmp = env_path.with_suffix(env_path.suffix + ".tmp")
        env_tmp.write_text(_env_text(args), encoding="utf-8")
        os.replace(env_tmp, env_path)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_tmp = report_path.with_suffix(report_path.suffix + ".tmp")
        report_tmp.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(report_tmp, report_path)
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--training-manifest", type=Path, required=True)
    parser.add_argument("--registration-report", type=Path, required=True)
    parser.add_argument("--corpus-manifest", type=Path, required=True)
    parser.add_argument("--regression-manifest", type=Path, required=True)
    parser.add_argument("--regression-report", type=Path, required=True)
    parser.add_argument("--model-name", required=True)
    parser.add_argument("--endpoint", default="http://127.0.0.1:11434/api/chat")
    parser.add_argument("--keep-alive", default="30m")
    parser.add_argument("--timeout-seconds", type=float, default=3.0)
    parser.add_argument("--min-pass-rate", type=float, default=0.95)
    parser.add_argument("--min-field-accuracy", type=float, default=0.98)
    parser.add_argument("--min-local-backend-rate", type=float, default=0.98)
    parser.add_argument("--min-model-participation-rate", type=float, default=0.98)
    parser.add_argument("--max-p95-ms", type=float, default=4000.0)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument(
        "--promotion-record",
        type=Path,
        default=DEFAULT_REPORT,
        help="Registro guarded previo con hashes que debe mantenerse valido.",
    )
    parser.add_argument(
        "--max-benchmark-age-seconds",
        type=float,
        default=DEFAULT_MAX_BENCHMARK_AGE_SECONDS,
        help="Antiguedad maxima del benchmark local ligado al commit actual.",
    )
    parser.add_argument("--execute", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = activate(args)
    except (PromotionError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(json.dumps({"schema": ACTIVATION_SCHEMA, "ok": False, "error": str(exc)}))
        return 2
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
