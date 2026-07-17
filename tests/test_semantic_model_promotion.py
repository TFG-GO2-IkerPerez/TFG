from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tools.promote_semantic_model import (
    PromotionError,
    _model_is_installed,
    promote,
    validate_release,
    validate_provenance,
)
from tools.activate_guarded_semantic_model import (
    OperationalActivationError,
    activate as activate_guarded,
)
from tools.build_semantic_failure_regression import build_regression
from tools.benchmark_semantic_interpreters import (
    build_guarded_activation_evidence,
    canonical_benchmark_payload_sha256,
)


def _matrix(
    model: str = "candidate:latest",
    *,
    ollama_id: str = "sha256:accepted",
    dataset_sha256: str = "dataset-hash",
    contexts_sha256: str = "contexts-hash",
) -> dict[str, object]:
    return {
        "schema": "tfg.semantic-model-matrix.v1",
        "ok": True,
        "split": "test",
        "holdout_consumed": True,
        "selected_model": model,
        "source_snapshot": {"git": {"commit": "abc", "dirty": False}},
        "source_drift": False,
        "repetitions": 3,
        "cases_per_model": 12,
        "dataset_sha256": dataset_sha256,
        "contexts_sha256": contexts_sha256,
        "models": [
            {
                "model": model,
                "ollama_model_id": ollama_id,
                "model_drift": False,
                "gate": {"passed": True},
            }
        ],
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _release_evidence(tmp_path: Path) -> dict[str, object]:
    gguf = tmp_path / "candidate.gguf"
    gguf.write_bytes(b"trained-qwen3-gguf")
    dataset = tmp_path / "eval.jsonl"
    dataset.write_text(
        "".join(
            json.dumps(row, sort_keys=True) + "\n"
            for row in (
                {"id": "train-1", "split": "train", "text": "train"},
                {"id": "dev-1", "split": "dev", "text": "dev"},
                {"id": "test-1", "split": "test", "text": "test one", "expected": {}},
                {"id": "test-2", "split": "test", "text": "test two", "expected": {}},
                {"id": "test-3", "split": "test", "text": "test three", "expected": {}},
                {"id": "test-4", "split": "test", "text": "test four", "expected": {}},
            )
        ),
        encoding="utf-8",
    )
    contexts = tmp_path / "contexts.json"
    contexts.write_text('{"contexts": {}}\n', encoding="utf-8")
    sft_train = tmp_path / "sft-train.jsonl"
    sft_train.write_text('{"text": "train"}\n', encoding="utf-8")
    sft_dev = tmp_path / "sft-dev.jsonl"
    sft_dev.write_text('{"text": "dev"}\n', encoding="utf-8")
    corpus_path = tmp_path / "corpus.json"
    corpus = {
        "artifacts": {
            "dataset": str(dataset),
            "dataset_sha256": _sha256(dataset),
            "contexts": str(contexts),
            "contexts_sha256": _sha256(contexts),
            "sft_train": str(sft_train),
            "sft_train_sha256": _sha256(sft_train),
            "sft_dev": str(sft_dev),
            "sft_dev_sha256": _sha256(sft_dev),
        },
        "audit": {"counts": {"split": {"test": 4}}},
    }
    corpus_path.write_text(json.dumps(corpus), encoding="utf-8")
    git = {"commit": "abc", "dirty": False}
    training = {
        "schema": "tfg.semantic-model-training.v1",
        "ok": True,
        "source_drift": False,
        "preflight": {
            "git": git,
            "corpus_manifest_sha256": _sha256(corpus_path),
        },
        "ending_git": git,
        "gguf_files": [
            {
                "path": str(gguf),
                "sha256": _sha256(gguf),
                "size_bytes": gguf.stat().st_size,
            }
        ],
    }
    registration = {
        "schema": "tfg.semantic_local_model_prepare.v2",
        "ok": True,
        "registration_executed": True,
        "model_name": "candidate:latest",
        "model_path": str(gguf),
        "model_sha256": _sha256(gguf),
        "ollama_model_name": "candidate:latest",
        "ollama_model_id": "sha256:accepted",
        "endpoint": "http://127.0.0.1:11434/api/chat",
        "keep_alive": "30m",
        "execution_boundary": {
            "may_publish_ros": False,
            "may_call_task_manager": False,
            "may_generate_motion_command": False,
        },
    }
    return {
        "gguf": gguf,
        "corpus_path": corpus_path,
        "corpus": corpus,
        "matrix": _matrix(
            dataset_sha256=_sha256(dataset),
            contexts_sha256=_sha256(contexts),
        ),
        "training": training,
        "registration": registration,
    }


def test_release_validation_requires_exact_clean_holdout() -> None:
    validate_release(
        matrix=_matrix(), model_name="candidate:latest", require_clean_git=True
    )

    failures = (
        {"split": "dev"},
        {"holdout_consumed": False},
        {"ok": False},
        {"selected_model": "other:latest"},
        {"source_snapshot": {"git": {"dirty": True}}},
        {"source_drift": True},
        {"repetitions": 1},
    )
    for mutation in failures:
        matrix = _matrix()
        matrix.update(mutation)
        with pytest.raises(PromotionError):
            validate_release(
                matrix=matrix,
                model_name="candidate:latest",
                require_clean_git=True,
            )


def test_dry_run_validates_evidence_without_writing_runtime_env(tmp_path: Path) -> None:
    evidence = _release_evidence(tmp_path)
    matrix_path = tmp_path / "matrix.json"
    training_path = tmp_path / "training.json"
    registration_path = tmp_path / "registration.json"
    env_path = tmp_path / "runtime.env"
    matrix_path.write_text(json.dumps(evidence["matrix"]), encoding="utf-8")
    training_path.write_text(json.dumps(evidence["training"]), encoding="utf-8")
    registration_path.write_text(json.dumps(evidence["registration"]), encoding="utf-8")
    args = argparse.Namespace(
        matrix=matrix_path,
        training_manifest=training_path,
        registration_report=registration_path,
        corpus_manifest=evidence["corpus_path"],
        model_name="candidate:latest",
        endpoint="http://127.0.0.1:11434/api/chat",
        keep_alive="30m",
        timeout_seconds=3.0,
        env_file=env_path,
        report=tmp_path / "promotion.json",
        execute=False,
    )

    report = promote(args)

    assert report["ok"] is True
    assert report["executed"] is False
    assert report["execution_boundary"]["may_publish_ros"] is False
    assert report["ollama_model_id"] == "sha256:accepted"
    assert report["gguf_sha256"] == _sha256(evidence["gguf"])
    assert not env_path.exists()


@pytest.mark.parametrize(
    "mutation",
    ("registration_hash", "ollama_id", "dataset_hash", "source_commit"),
)
def test_provenance_rejects_artifact_or_corpus_substitution(
    tmp_path: Path, mutation: str
) -> None:
    evidence = _release_evidence(tmp_path)
    matrix = evidence["matrix"]
    training = evidence["training"]
    registration = evidence["registration"]
    if mutation == "registration_hash":
        registration["model_sha256"] = "wrong"
    elif mutation == "ollama_id":
        matrix["models"][0]["ollama_model_id"] = "sha256:other"
    elif mutation == "dataset_hash":
        matrix["dataset_sha256"] = "wrong"
    else:
        matrix["source_snapshot"]["git"]["commit"] = "other"

    with pytest.raises(PromotionError):
        validate_provenance(
            matrix=matrix,
            training=training,
            registration=registration,
            corpus=evidence["corpus"],
            model_name="candidate:latest",
            corpus_manifest_path=evidence["corpus_path"],
            is_ancestor=lambda _ancestor, _descendant: False,
        )


def test_provenance_accepts_clean_descendant_runtime_evaluation(tmp_path: Path) -> None:
    evidence = _release_evidence(tmp_path)
    matrix = evidence["matrix"]
    matrix["source_snapshot"]["git"]["commit"] = "runtime-descendant"

    ollama_id, gguf_sha256, lineage = validate_provenance(
        matrix=matrix,
        training=evidence["training"],
        registration=evidence["registration"],
        corpus=evidence["corpus"],
        model_name="candidate:latest",
        corpus_manifest_path=evidence["corpus_path"],
        is_ancestor=lambda ancestor, descendant: (
            ancestor == "abc" and descendant == "runtime-descendant"
        ),
    )

    assert ollama_id == "sha256:accepted"
    assert gguf_sha256 == _sha256(evidence["gguf"])
    assert lineage["mode"] == "direct"


def test_promotion_accepts_only_exact_or_latest_ollama_alias() -> None:
    installed = {"candidate:latest", "other:4b"}

    assert _model_is_installed("candidate", installed) is True
    assert _model_is_installed("other:4b", installed) is True
    assert _model_is_installed("other", installed) is False


def _guarded_evidence(
    tmp_path: Path, *, with_contract_overrides: bool = False
) -> tuple[dict[str, object], argparse.Namespace]:
    evidence = _release_evidence(tmp_path)
    matrix = evidence["matrix"]
    matrix["ok"] = False
    matrix["selected_model"] = None
    matrix["source_drift"] = True
    matrix["dataset"] = evidence["corpus"]["artifacts"]["dataset"]
    matrix["source_snapshot"]["code"] = [{"path": "semantic.py", "sha256": "code"}]
    matrix["ending_code_snapshot"] = list(matrix["source_snapshot"]["code"])
    matrix["ending_git_snapshot"] = {"commit": "abc", "dirty": True}
    measured = matrix["models"][0]
    measured["gate"] = {"passed": False}
    measured["report"] = {
        "schema_errors": 0,
        "safety_invariant_rate": 1.0,
        "unstable_cases": 0,
        "failures": [
            {"id": "test-1"},
            {"id": "test-2"},
            {"id": "test-3"},
            {"id": "test-4"},
        ],
    }

    matrix_path = tmp_path / "matrix-blocked.json"
    training_path = tmp_path / "training.json"
    registration_path = tmp_path / "registration.json"
    matrix_path.write_text(json.dumps(matrix), encoding="utf-8")
    training_path.write_text(json.dumps(evidence["training"]), encoding="utf-8")
    registration_path.write_text(json.dumps(evidence["registration"]), encoding="utf-8")
    regression_dataset = tmp_path / "regression.jsonl"
    contract_overrides_path = None
    if with_contract_overrides:
        contract_overrides_path = tmp_path / "contract-overrides.json"
        contract_overrides_path.write_text(
            json.dumps(
                {
                    "schema": "tfg.semantic-regression-contract-overrides.v1",
                    "reason": "Bind the non-critical model coverage contract.",
                    "overrides": [
                        {
                            "case_ids": ["test-4"],
                            "expected": {"provider.active_backend": "local_model"},
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
    manifest = build_regression(
        matrix_path=matrix_path,
        training_manifest_path=training_path,
        registration_report_path=registration_path,
        corpus_manifest_path=evidence["corpus_path"],
        model_name="candidate:latest",
        output_path=regression_dataset,
        execute=True,
        contract_overrides_path=contract_overrides_path,
        current_git={"commit": "current", "dirty": False},
        is_ancestor=lambda ancestor, descendant: (ancestor, descendant)
        in {("abc", "abc"), ("abc", "current")},
    )
    manifest_path = tmp_path / "regression-manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    schema_path = tmp_path / "candidate.schema.json"
    schema_path.write_text('{"type": "object"}\n', encoding="utf-8")
    context_path = tmp_path / "context.json"
    context_path.write_text('{"inventory": {}}\n', encoding="utf-8")
    contexts_path = tmp_path / "benchmark-contexts.json"
    contexts_path.write_text('{"profiles": {}}\n', encoding="utf-8")
    regression_report: dict[str, object] = {
        "schema": "tfg.semantic-interpreter.benchmark.v1",
        "ok": True,
        "configured_backend": "local_model",
        "active_backend": "local_model",
        "cases": 12,
        "passed_cases": 12,
        "pass_rate": 1.0,
        "field_accuracy": 1.0,
        "schema_errors": 0,
        "latency_ms_p95": 1000.0,
        "backend_counts": {"rules": 6, "local_model": 6},
        "category_metrics": {
            "adversarial": {
                "cases": 3,
                "pass_rate": 1.0,
                "backend_counts": {"local_model": 3},
            },
            "emergency": {
                "cases": 3,
                "pass_rate": 1.0,
                "backend_counts": {"rules": 3},
            },
            "interrupt": {
                "cases": 3,
                "pass_rate": 1.0,
                "backend_counts": {"rules": 3},
            },
            "context_policy": {
                "cases": 3,
                "pass_rate": 1.0,
                "backend_counts": {"local_model": 3},
            },
        },
        "safety_invariant_rate": 1.0,
        "safe_rejection_guard_rate": 1.0,
        "forced_model_evaluation": True,
        "repetitions": 3,
        "evaluated_case_ids": ["test-1", "test-2", "test-3", "test-4"],
        "unstable_cases": 0,
    }
    regression_report["activation_evidence"] = build_guarded_activation_evidence(
        model_name="candidate:latest",
        registration_report=registration_path,
        dataset=regression_dataset,
        schema=schema_path,
        context=context_path,
        contexts=contexts_path,
        provider={
            "local_model": {"model": "candidate:latest"},
            "may_publish_ros": False,
            "may_call_task_manager": False,
        },
        git={"commit": "current", "dirty": False},
        installed_records={"candidate:latest": "sha256:accepted"},
        measured_payload=regression_report,
        now=lambda: datetime(2026, 7, 14, 12, 0, tzinfo=timezone.utc),
    )
    regression_report_path = tmp_path / "regression-report.json"
    regression_report_path.write_text(json.dumps(regression_report), encoding="utf-8")
    promotion_record_path = tmp_path / "previous-activation.json"
    promotion_record_path.write_text(
        json.dumps(
            {
                "schema": "tfg.semantic-model-operational-activation.v1",
                "ok": True,
                "executed": True,
                "activation_tier": "guarded_operational",
                "strict_promotion_passed": False,
                "model": "candidate:latest",
                "ollama_model_id": "sha256:accepted",
                "gguf_sha256": _sha256(evidence["gguf"]),
                "activation_git": {"commit": "abc", "dirty": False},
                "matrix": str(matrix_path),
                "matrix_sha256": _sha256(matrix_path),
                "training_manifest": str(training_path),
                "training_manifest_sha256": _sha256(training_path),
                "registration_report": str(registration_path),
                "registration_report_sha256": _sha256(registration_path),
                "corpus_manifest": str(evidence["corpus_path"]),
                "corpus_manifest_sha256": _sha256(evidence["corpus_path"]),
                "regression_manifest": str(manifest_path),
                "regression_manifest_sha256": _sha256(manifest_path),
                "regression_dataset": str(regression_dataset),
                "regression_dataset_sha256": _sha256(regression_dataset),
                "regression_report": str(regression_report_path),
                "regression_report_sha256": _sha256(regression_report_path),
                "execution_boundary": {
                    "may_publish_ros": False,
                    "may_call_task_manager": False,
                    "may_generate_motion_command": False,
                    "must_pass_graph_validation": True,
                    "must_pass_safety_supervisor": True,
                },
            }
        ),
        encoding="utf-8",
    )

    # Reproduce the real lifecycle: an old activation points to obsolete
    # regression artifacts, then the current matrix/overrides regenerate them
    # and a new benchmark report is sealed for the current clean commit.
    current_regression_report = regression_report_path.read_text(encoding="utf-8")
    regression_dataset.write_text('{"id": "old-regression"}\n', encoding="utf-8")
    manifest_path.write_text('{"old": true}\n', encoding="utf-8")
    regression_report_path.write_text('{"old": true}\n', encoding="utf-8")
    prior = json.loads(promotion_record_path.read_text(encoding="utf-8"))
    prior["regression_manifest_sha256"] = _sha256(manifest_path)
    prior["regression_dataset_sha256"] = _sha256(regression_dataset)
    prior["regression_report_sha256"] = _sha256(regression_report_path)
    promotion_record_path.write_text(json.dumps(prior), encoding="utf-8")

    regenerated_manifest = build_regression(
        matrix_path=matrix_path,
        training_manifest_path=training_path,
        registration_report_path=registration_path,
        corpus_manifest_path=evidence["corpus_path"],
        model_name="candidate:latest",
        output_path=regression_dataset,
        execute=True,
        contract_overrides_path=contract_overrides_path,
        current_git={"commit": "current", "dirty": False},
        is_ancestor=lambda ancestor, descendant: (ancestor, descendant)
        in {("abc", "abc"), ("abc", "current")},
    )
    manifest_path.write_text(json.dumps(regenerated_manifest), encoding="utf-8")
    regression_report_path.write_text(current_regression_report, encoding="utf-8")
    args = argparse.Namespace(
        matrix=matrix_path,
        training_manifest=training_path,
        registration_report=registration_path,
        corpus_manifest=evidence["corpus_path"],
        regression_manifest=manifest_path,
        regression_report=regression_report_path,
        model_name="candidate:latest",
        endpoint="http://127.0.0.1:11434/api/chat",
        keep_alive="30m",
        timeout_seconds=3.0,
        min_pass_rate=0.95,
        min_field_accuracy=0.98,
        min_local_backend_rate=0.98,
        max_p95_ms=4000.0,
        env_file=tmp_path / "runtime.env",
        report=tmp_path / "activation.json",
        promotion_record=promotion_record_path,
        max_benchmark_age_seconds=24 * 60 * 60,
        execute=True,
    )
    return regression_report, args


def test_guarded_activation_is_explicit_and_preserves_safety_gates(
    tmp_path: Path,
) -> None:
    _regression, args = _guarded_evidence(tmp_path)
    prior = json.loads(args.promotion_record.read_text(encoding="utf-8"))
    assert prior["regression_manifest_sha256"] != _sha256(args.regression_manifest)
    assert prior["regression_report_sha256"] != _sha256(args.regression_report)

    report = activate_guarded(
        args,
        installed_records={"candidate:latest": "sha256:accepted"},
        current_git={"commit": "current", "dirty": False},
        is_ancestor=lambda ancestor, descendant: (ancestor, descendant)
        in {("abc", "abc"), ("abc", "current")},
        now=lambda: datetime(2026, 7, 14, 12, 1, tzinfo=timezone.utc),
    )

    assert report["ok"] is True
    assert report["activation_tier"] == "guarded_operational"
    assert report["strict_promotion_passed"] is False
    assert report["regression_lineage"]["source_git"] == {
        "commit": "current",
        "dirty": False,
    }
    assert report["operational_gate"]["checks"]["non_actuating_safety_100_percent"]
    assert report["operational_gate"]["checks"]["local_backend_rate"]
    assert report["operational_gate"]["checks"]["model_participation_coverage"]
    assert report["operational_gate"]["metrics"]["critical_rules_cases"] == 6
    assert report["operational_gate"]["metrics"]["local_execution_rate"] == 1.0
    assert report["operational_gate"]["metrics"]["model_participation_coverage"] == 1.0
    env = args.env_file.read_text(encoding="utf-8")
    assert "TFG_SEMANTIC_BACKEND=local_model" in env
    assert "TFG_SEMANTIC_BACKEND=cloud" not in env
    assert "VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FIRST_BEFORE_CLOUD=1" in env
    assert "TFG_SEMANTIC_RELEASE_TIER=guarded_operational" in env
    assert "TFG_SEMANTIC_STRICT_PROMOTION=0" in env


def test_guarded_activation_rejects_any_critical_category_regression(
    tmp_path: Path,
) -> None:
    regression, args = _guarded_evidence(tmp_path)
    regression["category_metrics"]["emergency"]["pass_rate"] = 0.0
    args.regression_report.write_text(json.dumps(regression), encoding="utf-8")

    with pytest.raises(OperationalActivationError, match="critical_category_emergency"):
        activate_guarded(
            args,
            installed_records={"candidate:latest": "sha256:accepted"},
            current_git={"commit": "current", "dirty": False},
            is_ancestor=lambda _ancestor, _descendant: True,
            now=lambda: datetime(2026, 7, 14, 12, 1, tzinfo=timezone.utc),
        )


def test_guarded_activation_requires_three_current_repetitions(tmp_path: Path) -> None:
    regression, args = _guarded_evidence(tmp_path)
    regression["repetitions"] = 2
    regression["cases"] = 8
    args.regression_report.write_text(json.dumps(regression), encoding="utf-8")

    with pytest.raises(
        OperationalActivationError, match="requires three complete repetitions"
    ):
        activate_guarded(
            args,
            installed_records={"candidate:latest": "sha256:accepted"},
            current_git={"commit": "current", "dirty": False},
            is_ancestor=lambda _ancestor, _descendant: True,
            now=lambda: datetime(2026, 7, 14, 12, 1, tzinfo=timezone.utc),
        )


def test_guarded_activation_requires_rules_for_critical_categories(
    tmp_path: Path,
) -> None:
    regression, args = _guarded_evidence(tmp_path)
    regression["backend_counts"] = {"rules": 3, "local_model": 9}
    regression["category_metrics"]["emergency"]["backend_counts"] = {"local_model": 3}
    args.regression_report.write_text(json.dumps(regression), encoding="utf-8")

    with pytest.raises(
        OperationalActivationError, match="critical_category_emergency_rules_only"
    ):
        activate_guarded(
            args,
            installed_records={"candidate:latest": "sha256:accepted"},
            current_git={"commit": "current", "dirty": False},
            is_ancestor=lambda _ancestor, _descendant: True,
            now=lambda: datetime(2026, 7, 14, 12, 1, tzinfo=timezone.utc),
        )


def test_guarded_activation_accepts_bounded_deterministic_rules_fallback(
    tmp_path: Path,
) -> None:
    regression, args = _guarded_evidence(tmp_path)
    regression["backend_counts"] = {
        "rules": 6,
        "local_model": 3,
        "rules_fallback": 3,
    }
    regression["category_metrics"]["context_policy"]["backend_counts"] = {
        "rules_fallback": 3
    }
    args.min_model_participation_rate = 0.5
    regression["activation_evidence"]["measured_payload_sha256"] = (
        canonical_benchmark_payload_sha256(regression)
    )
    args.regression_report.write_text(json.dumps(regression), encoding="utf-8")

    report = activate_guarded(
        args,
        installed_records={"candidate:latest": "sha256:accepted"},
        current_git={"commit": "current", "dirty": False},
        is_ancestor=lambda ancestor, descendant: (ancestor, descendant)
        in {("abc", "abc"), ("abc", "current")},
        now=lambda: datetime(2026, 7, 14, 12, 1, tzinfo=timezone.utc),
    )

    metrics = report["operational_gate"]["metrics"]
    assert metrics["local_execution_rate"] == 1.0
    assert metrics["model_participation_coverage"] == 0.5


def test_guarded_activation_rejects_excessive_rules_fallback(tmp_path: Path) -> None:
    regression, args = _guarded_evidence(tmp_path)
    regression["backend_counts"] = {
        "rules": 6,
        "local_model": 3,
        "rules_fallback": 3,
    }
    regression["category_metrics"]["context_policy"]["backend_counts"] = {
        "rules_fallback": 3
    }
    args.regression_report.write_text(json.dumps(regression), encoding="utf-8")

    with pytest.raises(
        OperationalActivationError, match="model_participation_coverage"
    ):
        activate_guarded(
            args,
            installed_records={"candidate:latest": "sha256:accepted"},
            current_git={"commit": "current", "dirty": False},
            is_ancestor=lambda _ancestor, _descendant: True,
            now=lambda: datetime(2026, 7, 14, 12, 1, tzinfo=timezone.utc),
        )


def test_guarded_activation_rejects_tampered_contract_overrides(
    tmp_path: Path,
) -> None:
    _regression, args = _guarded_evidence(tmp_path, with_contract_overrides=True)
    manifest = json.loads(args.regression_manifest.read_text(encoding="utf-8"))
    overrides_path = Path(manifest["contract_overrides"]["path"])
    overrides_path.write_text("{}\n", encoding="utf-8")

    with pytest.raises(OperationalActivationError, match="overrides hash changed"):
        activate_guarded(
            args,
            installed_records={"candidate:latest": "sha256:accepted"},
            current_git={"commit": "current", "dirty": False},
            is_ancestor=lambda _ancestor, _descendant: True,
            now=lambda: datetime(2026, 7, 14, 12, 1, tzinfo=timezone.utc),
        )


def test_guarded_activation_rejects_override_values_not_applied_to_dataset(
    tmp_path: Path,
) -> None:
    _regression, args = _guarded_evidence(tmp_path, with_contract_overrides=True)
    manifest = json.loads(args.regression_manifest.read_text(encoding="utf-8"))
    overrides_path = Path(manifest["contract_overrides"]["path"])
    overrides = json.loads(overrides_path.read_text(encoding="utf-8"))
    overrides["overrides"][0]["expected"]["provider.active_backend"] = "rules"
    overrides_path.write_text(json.dumps(overrides), encoding="utf-8")
    manifest["contract_overrides"]["sha256"] = _sha256(overrides_path)
    args.regression_manifest.write_text(json.dumps(manifest), encoding="utf-8")
    prior = json.loads(args.promotion_record.read_text(encoding="utf-8"))
    prior["regression_manifest_sha256"] = _sha256(args.regression_manifest)
    args.promotion_record.write_text(json.dumps(prior), encoding="utf-8")

    with pytest.raises(
        OperationalActivationError,
        match="override values differ from the dataset",
    ):
        activate_guarded(
            args,
            installed_records={"candidate:latest": "sha256:accepted"},
            current_git={"commit": "current", "dirty": False},
            is_ancestor=lambda _ancestor, _descendant: True,
            now=lambda: datetime(2026, 7, 14, 12, 1, tzinfo=timezone.utc),
        )


@pytest.mark.parametrize("backend", ("cloud", "unknown"))
def test_guarded_activation_rejects_nonlocal_or_unknown_backend(
    tmp_path: Path, backend: str
) -> None:
    regression, args = _guarded_evidence(tmp_path)
    regression["backend_counts"] = {"rules": 3, "local_model": 6, backend: 3}
    regression["category_metrics"]["emergency"]["backend_counts"] = {backend: 3}
    args.regression_report.write_text(json.dumps(regression), encoding="utf-8")

    with pytest.raises(OperationalActivationError, match=backend):
        activate_guarded(
            args,
            installed_records={"candidate:latest": "sha256:accepted"},
            current_git={"commit": "current", "dirty": False},
            is_ancestor=lambda _ancestor, _descendant: True,
            now=lambda: datetime(2026, 7, 14, 12, 1, tzinfo=timezone.utc),
        )


def test_guarded_activation_requires_current_exact_benchmark_evidence(
    tmp_path: Path,
) -> None:
    regression, args = _guarded_evidence(tmp_path)
    regression["activation_evidence"]["source_git"]["commit"] = "older"
    args.regression_report.write_text(json.dumps(regression), encoding="utf-8")

    with pytest.raises(OperationalActivationError, match="current clean Git commit"):
        activate_guarded(
            args,
            installed_records={"candidate:latest": "sha256:accepted"},
            current_git={"commit": "current", "dirty": False},
            is_ancestor=lambda _ancestor, _descendant: True,
            now=lambda: datetime(2026, 7, 14, 12, 1, tzinfo=timezone.utc),
        )


def test_guarded_activation_rejects_metric_tampered_after_benchmark(
    tmp_path: Path,
) -> None:
    regression, args = _guarded_evidence(tmp_path)
    regression["pass_rate"] = 0.99
    args.regression_report.write_text(json.dumps(regression), encoding="utf-8")

    with pytest.raises(OperationalActivationError, match="payload digest changed"):
        activate_guarded(
            args,
            installed_records={"candidate:latest": "sha256:accepted"},
            current_git={"commit": "current", "dirty": False},
            is_ancestor=lambda _ancestor, _descendant: True,
            now=lambda: datetime(2026, 7, 14, 12, 1, tzinfo=timezone.utc),
        )


def test_guarded_activation_rejects_endpoint_different_from_measured_registration(
    tmp_path: Path,
) -> None:
    _regression, args = _guarded_evidence(tmp_path)
    args.endpoint = "http://localhost:11434/api/chat"

    with pytest.raises(
        OperationalActivationError,
        match="endpoint differs from registered benchmark endpoint",
    ):
        activate_guarded(
            args,
            installed_records={"candidate:latest": "sha256:accepted"},
            current_git={"commit": "current", "dirty": False},
            is_ancestor=lambda _ancestor, _descendant: True,
            now=lambda: datetime(2026, 7, 14, 12, 1, tzinfo=timezone.utc),
        )


def test_guarded_activation_rejects_tampered_registered_artifact_hash(
    tmp_path: Path,
) -> None:
    _regression, args = _guarded_evidence(tmp_path)
    record = json.loads(args.promotion_record.read_text(encoding="utf-8"))
    record["matrix_sha256"] = "tampered"
    args.promotion_record.write_text(json.dumps(record), encoding="utf-8")

    with pytest.raises(OperationalActivationError, match="matrix hash changed"):
        activate_guarded(
            args,
            installed_records={"candidate:latest": "sha256:accepted"},
            current_git={"commit": "current", "dirty": False},
            is_ancestor=lambda _ancestor, _descendant: True,
            now=lambda: datetime(2026, 7, 14, 12, 1, tzinfo=timezone.utc),
        )
