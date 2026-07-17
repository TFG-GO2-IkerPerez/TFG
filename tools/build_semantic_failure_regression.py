#!/usr/bin/env python3
"""Freeze every unique failed holdout case as a deterministic regression set."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Callable

try:
    from .promote_semantic_model import (
        PromotionError,
        _git_is_ancestor,
        validate_provenance,
    )
except ImportError:  # pragma: no cover - direct script execution
    from promote_semantic_model import (
        PromotionError,
        _git_is_ancestor,
        validate_provenance,
    )

REPO_ROOT = Path(__file__).resolve().parents[1]
MATRIX_SCHEMA = "tfg.semantic-model-matrix.v1"
MANIFEST_SCHEMA = "tfg.semantic-failure-regression.v1"
OVERRIDES_SCHEMA = "tfg.semantic-regression-contract-overrides.v1"
LINEAGE_SCHEMA = "tfg.semantic-failure-regression-lineage.v1"
ALLOWED_OVERRIDE_FIELDS = frozenset({"object", "provider.active_backend"})
EXECUTION_BOUNDARY = {
    "may_publish_ros": False,
    "may_call_task_manager": False,
    "may_generate_motion_command": False,
    "must_pass_graph_validation": True,
    "must_pass_safety_supervisor": True,
}


class RegressionBuildError(ValueError):
    """Raised when failed holdout evidence cannot be frozen reproducibly."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _artifact(path: Path) -> dict[str, str]:
    resolved = path.expanduser().resolve()
    return {"path": str(resolved), "sha256": _sha256(resolved)}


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
        raise RegressionBuildError("cannot establish current Git state")
    return {"commit": commit.stdout.strip(), "dirty": bool(status.stdout.strip())}


def _load_object(path: Path, label: str) -> dict[str, Any]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise RegressionBuildError(f"{label} not found: {resolved}")
    payload = json.loads(resolved.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise RegressionBuildError(f"{label} must be a JSON object")
    return payload


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise RegressionBuildError(f"frozen dataset not found: {resolved}")
    rows: list[dict[str, Any]] = []
    seen_ids: dict[str, int] = {}
    for line_number, raw in enumerate(
        resolved.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not raw.strip():
            continue
        row = json.loads(raw)
        if not isinstance(row, dict) or not str(row.get("id") or ""):
            raise RegressionBuildError(
                f"invalid dataset row at {resolved}:{line_number}"
            )
        case_id = str(row["id"])
        if case_id in seen_ids:
            raise RegressionBuildError(
                "duplicate dataset case ID "
                f"{case_id}: lines {seen_ids[case_id]} and {line_number}"
            )
        seen_ids[case_id] = line_number
        rows.append(row)
    return rows


def _apply_contract_overrides(
    rows: list[dict[str, Any]], overrides_path: Path | None
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    if overrides_path is None:
        return rows, None

    resolved = overrides_path.expanduser().resolve()
    payload = _load_object(resolved, "regression contract overrides")
    if payload.get("schema") != OVERRIDES_SCHEMA:
        raise RegressionBuildError("unexpected regression contract overrides schema")
    if not str(payload.get("reason") or "").strip():
        raise RegressionBuildError("regression contract overrides require a reason")
    overrides = payload.get("overrides")
    if not isinstance(overrides, list) or not overrides:
        raise RegressionBuildError(
            "regression contract overrides must be a non-empty list"
        )

    rows_by_id = {
        str(row["id"]): json.loads(json.dumps(row, ensure_ascii=False)) for row in rows
    }
    applied_ids: list[str] = []
    seen_ids: set[str] = set()
    for index, override in enumerate(overrides, start=1):
        if not isinstance(override, dict):
            raise RegressionBuildError(f"contract override {index} must be an object")
        case_ids = override.get("case_ids")
        expected = override.get("expected")
        if (
            not isinstance(case_ids, list)
            or not case_ids
            or not all(isinstance(case_id, str) and case_id for case_id in case_ids)
        ):
            raise RegressionBuildError(
                f"contract override {index} requires non-empty string case_ids"
            )
        if not isinstance(expected, dict) or not expected:
            raise RegressionBuildError(
                f"contract override {index} requires a non-empty expected object"
            )
        forbidden = sorted(set(expected) - ALLOWED_OVERRIDE_FIELDS)
        if forbidden:
            raise RegressionBuildError(
                "contract overrides cannot change semantic or safety fields: "
                + ", ".join(forbidden)
            )
        for case_id in case_ids:
            if case_id in seen_ids:
                raise RegressionBuildError(
                    f"duplicate contract override case: {case_id}"
                )
            row = rows_by_id.get(case_id)
            if row is None:
                raise RegressionBuildError(
                    f"contract override case is not in failed regression: {case_id}"
                )
            row_expected = row.get("expected")
            if not isinstance(row_expected, dict):
                raise RegressionBuildError(
                    f"regression case has no expected object: {case_id}"
                )
            row_expected.update(expected)
            seen_ids.add(case_id)
            applied_ids.append(case_id)

    return [rows_by_id[str(row["id"])] for row in rows], {
        "path": str(resolved),
        "sha256": _sha256(resolved),
        "schema": OVERRIDES_SCHEMA,
        "reason": str(payload.get("reason") or ""),
        "applied_case_count": len(applied_ids),
        "applied_case_ids": sorted(applied_ids),
    }


def build_regression(
    *,
    matrix_path: Path,
    training_manifest_path: Path,
    registration_report_path: Path,
    corpus_manifest_path: Path,
    model_name: str,
    output_path: Path,
    execute: bool,
    contract_overrides_path: Path | None = None,
    current_git: dict[str, Any] | None = None,
    is_ancestor: Callable[[str, str], bool] | None = None,
) -> dict[str, Any]:
    matrix_path = matrix_path.expanduser().resolve()
    training_manifest_path = training_manifest_path.expanduser().resolve()
    registration_report_path = registration_report_path.expanduser().resolve()
    corpus_manifest_path = corpus_manifest_path.expanduser().resolve()
    matrix = _load_object(matrix_path, "holdout matrix")
    training = _load_object(training_manifest_path, "training manifest")
    registration = _load_object(registration_report_path, "registration report")
    corpus = _load_object(corpus_manifest_path, "corpus manifest")
    if matrix.get("schema") != MATRIX_SCHEMA:
        raise RegressionBuildError("unexpected holdout matrix schema")
    if matrix.get("split") != "test" or matrix.get("holdout_consumed") is not True:
        raise RegressionBuildError("matrix is not a consumed test holdout")
    if int(matrix.get("repetitions", 0)) < 1:
        raise RegressionBuildError("matrix has no measured repetitions")

    git = current_git or _git_snapshot()
    current_commit = str(git.get("commit") or "")
    if git.get("dirty") is not False or not current_commit:
        raise RegressionBuildError(
            "regression generation requires the current clean Git HEAD"
        )
    ancestry_check = is_ancestor or _git_is_ancestor
    try:
        ollama_id, model_sha256, corpus_lineage = validate_provenance(
            matrix=matrix,
            training=training,
            registration=registration,
            corpus=corpus,
            model_name=model_name,
            corpus_manifest_path=corpus_manifest_path,
            require_measured_gate=False,
            is_ancestor=ancestry_check,
        )
    except PromotionError as exc:
        raise RegressionBuildError(
            f"regression source lineage is invalid: {exc}"
        ) from exc
    evaluation_commit = str(
        matrix.get("source_snapshot", {}).get("git", {}).get("commit") or ""
    )
    if not evaluation_commit or (
        evaluation_commit != current_commit
        and not ancestry_check(evaluation_commit, current_commit)
    ):
        raise RegressionBuildError(
            "current Git HEAD must descend from the measured holdout source"
        )

    model_entries = matrix.get("models")
    model_entries = model_entries if isinstance(model_entries, list) else []
    measured = next(
        (
            entry
            for entry in model_entries
            if isinstance(entry, dict) and entry.get("model") == model_name
        ),
        None,
    )
    if measured is None:
        raise RegressionBuildError(f"model not measured by matrix: {model_name}")
    report = measured.get("report")
    report = report if isinstance(report, dict) else {}
    failures = report.get("failures")
    failures = failures if isinstance(failures, list) else []
    failed_ids = sorted(
        {
            str(entry.get("id") or "")
            for entry in failures
            if isinstance(entry, dict) and str(entry.get("id") or "")
        }
    )
    if not failed_ids:
        raise RegressionBuildError("holdout report contains no failed case IDs")

    dataset_path = Path(str(matrix.get("dataset") or "")).expanduser().resolve()
    if _sha256(dataset_path) != str(matrix.get("dataset_sha256") or ""):
        raise RegressionBuildError("frozen dataset hash no longer matches the matrix")
    rows_by_id = {str(row["id"]): row for row in _load_jsonl(dataset_path)}
    missing = sorted(set(failed_ids) - set(rows_by_id))
    if missing:
        raise RegressionBuildError(
            "failed case IDs missing from frozen dataset: " + ", ".join(missing)
        )
    selected = [rows_by_id[case_id] for case_id in failed_ids]
    selected, override_evidence = _apply_contract_overrides(
        selected, contract_overrides_path
    )
    rendered = "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in selected
    )
    output_path = output_path.expanduser().resolve()
    if execute:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = output_path.with_suffix(output_path.suffix + ".tmp")
        temporary.write_text(rendered, encoding="utf-8")
        os.replace(temporary, output_path)

    manifest = {
        "schema": MANIFEST_SCHEMA,
        "ok": True,
        "executed": execute,
        "model": model_name,
        "matrix": str(matrix_path),
        "matrix_sha256": _sha256(matrix_path),
        "source_dataset": str(dataset_path),
        "source_dataset_sha256": _sha256(dataset_path),
        "output": str(output_path),
        "output_sha256": hashlib.sha256(rendered.encode("utf-8")).hexdigest(),
        "case_count": len(selected),
        "case_ids": failed_ids,
        "holdout_is_consumed_regression_evidence": True,
        "lineage": {
            "schema": LINEAGE_SCHEMA,
            "source_git": {"commit": current_commit, "dirty": False},
            "model": {
                "name": model_name,
                "ollama_model_id": ollama_id,
                "model_sha256": model_sha256,
            },
            "artifacts": {
                "matrix": _artifact(matrix_path),
                "training_manifest": _artifact(training_manifest_path),
                "registration_report": _artifact(registration_report_path),
                "corpus_manifest": _artifact(corpus_manifest_path),
                "source_dataset": _artifact(dataset_path),
            },
            "corpus_lineage": corpus_lineage,
            "execution_boundary": EXECUTION_BOUNDARY,
        },
    }
    if override_evidence is not None:
        manifest["contract_overrides"] = override_evidence
    return manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--training-manifest", type=Path, required=True)
    parser.add_argument("--registration-report", type=Path, required=True)
    parser.add_argument("--corpus-manifest", type=Path, required=True)
    parser.add_argument("--model-name", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--contract-overrides", type=Path, default=None)
    parser.add_argument("--execute", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        manifest = build_regression(
            matrix_path=args.matrix,
            training_manifest_path=args.training_manifest,
            registration_report_path=args.registration_report,
            corpus_manifest_path=args.corpus_manifest,
            model_name=args.model_name,
            output_path=args.output,
            execute=bool(args.execute),
            contract_overrides_path=args.contract_overrides,
        )
        if args.execute and args.manifest is not None:
            manifest_path = args.manifest.expanduser().resolve()
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True)
                + "\n",
                encoding="utf-8",
            )
    except (RegressionBuildError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(json.dumps({"schema": MANIFEST_SCHEMA, "ok": False, "error": str(exc)}))
        return 2
    print(json.dumps(manifest, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
