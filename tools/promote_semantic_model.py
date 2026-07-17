#!/usr/bin/env python3
"""Promote a locally registered semantic model only after a clean holdout gate."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any, Callable

try:
    from .semantic_corpus_lineage import (
        CorpusLineageError,
        validate_frozen_corpus_lineage,
    )
except ImportError:  # pragma: no cover - direct script execution
    from semantic_corpus_lineage import (
        CorpusLineageError,
        validate_frozen_corpus_lineage,
    )

REPO_ROOT = Path(__file__).resolve().parents[1]
PROMOTION_SCHEMA = "tfg.semantic-model-promotion.v1"
MATRIX_SCHEMA = "tfg.semantic-model-matrix.v1"
DEFAULT_ENV = REPO_ROOT / "var" / "semantic" / "local_model.env"
DEFAULT_REPORT = REPO_ROOT / "var" / "semantic" / "model_promotion.json"
DEFAULT_CORPUS_MANIFEST = REPO_ROOT / "var" / "semantic" / "corpus" / "manifest.json"
DEFAULT_REGISTRATION_REPORT = (
    REPO_ROOT / "var" / "semantic" / "candidates" / "model_registration.json"
)


class PromotionError(ValueError):
    """Raised when release evidence is insufficient for activation."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_object(path: Path, label: str) -> dict[str, Any]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise PromotionError(f"{label} not found: {resolved}")
    payload = json.loads(resolved.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise PromotionError(f"{label} must be a JSON object")
    return payload


def _installed_model_records() -> dict[str, str]:
    result = subprocess.run(
        ["ollama", "list"],
        cwd=REPO_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=15,
    )
    if result.returncode != 0:
        raise PromotionError(f"cannot query Ollama: {result.stderr.strip()}")
    records: dict[str, str] = {}
    for line in result.stdout.splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 2:
            records[fields[0]] = fields[1]
    return records


def _installed_models() -> set[str]:
    return set(_installed_model_records())


def _git_is_ancestor(ancestor: str, descendant: str) -> bool:
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", ancestor, descendant],
        cwd=REPO_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
        timeout=20,
    )
    return result.returncode == 0


def _model_is_installed(model: str, installed: set[str]) -> bool:
    if ":" in model:
        return model in installed
    return model in installed or f"{model}:latest" in installed


def _model_record(model: str, records: dict[str, str]) -> tuple[str, str] | None:
    if model in records:
        return model, records[model]
    if ":" not in model and f"{model}:latest" in records:
        alias = f"{model}:latest"
        return alias, records[alias]
    return None


def validate_release(
    *, matrix: dict[str, Any], model_name: str, require_clean_git: bool
) -> None:
    if matrix.get("schema") != MATRIX_SCHEMA:
        raise PromotionError("unexpected matrix schema")
    if matrix.get("split") != "test" or matrix.get("holdout_consumed") is not True:
        raise PromotionError("promotion requires the explicitly consumed test holdout")
    if matrix.get("ok") is not True or matrix.get("selected_model") != model_name:
        raise PromotionError("model did not pass every holdout promotion gate")
    source_snapshot = matrix.get("source_snapshot")
    source_snapshot = source_snapshot if isinstance(source_snapshot, dict) else {}
    git = source_snapshot.get("git")
    git = git if isinstance(git, dict) else {}
    if require_clean_git and git.get("dirty") is not False:
        raise PromotionError("holdout was not measured from a clean Git worktree")
    if matrix.get("source_drift") is not False:
        raise PromotionError("benchmark sources changed while holdout was running")
    if int(matrix.get("repetitions", 0)) < 3:
        raise PromotionError("holdout did not measure three deterministic repetitions")


def _validate_loopback(endpoint: str) -> None:
    parsed = urllib.parse.urlparse(str(endpoint or "").strip())
    if parsed.scheme != "http" or (parsed.hostname or "").lower() not in {
        "127.0.0.1",
        "localhost",
        "::1",
    }:
        raise PromotionError("runtime model endpoint must be loopback HTTP")


def validate_provenance(
    *,
    matrix: dict[str, Any],
    training: dict[str, Any],
    registration: dict[str, Any],
    corpus: dict[str, Any],
    model_name: str,
    corpus_manifest_path: Path,
    require_measured_gate: bool = True,
    is_ancestor: Callable[[str, str], bool] | None = None,
) -> tuple[str, str, dict[str, Any]]:
    if training.get("schema") != "tfg.semantic-model-training.v1":
        raise PromotionError("unexpected training manifest schema")
    if training.get("ok") is not True or training.get("source_drift") is not False:
        raise PromotionError("training did not finish from an unchanged clean source")
    preflight = training.get("preflight")
    preflight = preflight if isinstance(preflight, dict) else {}
    start_git = preflight.get("git")
    end_git = training.get("ending_git")
    if not isinstance(start_git, dict) or not isinstance(end_git, dict):
        raise PromotionError("training manifest has incomplete Git lineage")
    if start_git != end_git or start_git.get("dirty") is not False:
        raise PromotionError("training Git lineage is not clean and stable")
    matrix_git = matrix.get("source_snapshot", {}).get("git", {})
    training_commit = str(start_git.get("commit") or "")
    evaluation_commit = str(matrix_git.get("commit") or "")
    if (
        not training_commit
        or not evaluation_commit
        or matrix_git.get("dirty") is not False
    ):
        raise PromotionError("training or holdout Git lineage is incomplete")
    ancestry_check = is_ancestor or _git_is_ancestor
    if training_commit != evaluation_commit and not ancestry_check(
        training_commit, evaluation_commit
    ):
        raise PromotionError(
            "holdout source must be the training commit or a clean descendant"
        )

    expected_manifest_hash = str(preflight.get("corpus_manifest_sha256") or "")
    try:
        corpus_lineage = validate_frozen_corpus_lineage(
            corpus_manifest_path=corpus_manifest_path,
            corpus=corpus,
            expected_training_manifest_sha256=expected_manifest_hash,
        )
    except CorpusLineageError as exc:
        raise PromotionError(f"release corpus lineage is invalid: {exc}") from exc
    artifacts = corpus.get("artifacts")
    artifacts = artifacts if isinstance(artifacts, dict) else {}
    if matrix.get("dataset_sha256") != artifacts.get("dataset_sha256"):
        raise PromotionError("holdout dataset is not the frozen generated corpus")
    if matrix.get("contexts_sha256") != artifacts.get("contexts_sha256"):
        raise PromotionError("holdout contexts are not the frozen generated corpus")
    test_cases = int(
        corpus.get("audit", {}).get("counts", {}).get("split", {}).get("test", 0)
    )
    repetitions = int(matrix.get("repetitions", 0))
    if (
        test_cases <= 0
        or int(matrix.get("cases_per_model", 0)) != test_cases * repetitions
    ):
        raise PromotionError("holdout did not evaluate the complete frozen test split")

    if registration.get("schema") != "tfg.semantic_local_model_prepare.v2":
        raise PromotionError("unexpected model registration schema")
    if (
        registration.get("ok") is not True
        or registration.get("registration_executed") is not True
    ):
        raise PromotionError("candidate registration did not complete successfully")
    if registration.get("model_name") != model_name:
        raise PromotionError("registration report belongs to another model")
    ollama_id = str(registration.get("ollama_model_id") or "")
    if not ollama_id:
        raise PromotionError("registration report has no Ollama artifact ID")

    gguf_files = training.get("gguf_files")
    if not isinstance(gguf_files, list) or not gguf_files:
        raise PromotionError("training manifest has no accepted GGUF artifact")
    registered_sha = str(registration.get("model_sha256") or "")
    matching_gguf = next(
        (
            entry
            for entry in gguf_files
            if isinstance(entry, dict) and entry.get("sha256") == registered_sha
        ),
        None,
    )
    if matching_gguf is None:
        raise PromotionError(
            "registered model is not a GGUF produced by this training run"
        )
    gguf_path = Path(str(matching_gguf.get("path") or "")).expanduser().resolve()
    if not gguf_path.is_file() or _sha256(gguf_path) != registered_sha:
        raise PromotionError("trained GGUF is missing or its hash changed")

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
        raise PromotionError("holdout matrix has no measured model artifact")
    if require_measured_gate and measured.get("gate", {}).get("passed") is not True:
        raise PromotionError("holdout matrix has no passing measured model artifact")
    if (
        measured.get("model_drift") is not False
        or measured.get("ollama_model_id") != ollama_id
    ):
        raise PromotionError("holdout measured a different Ollama artifact")
    return ollama_id, registered_sha, corpus_lineage


def _env_text(args: argparse.Namespace) -> str:
    return "\n".join(
        (
            "# Generated by scripts/promote_semantic_model.sh after holdout acceptance.",
            "# Non-actuating local parser; Gemini remains optional final recovery.",
            "TFG_SEMANTIC_BACKEND=cloud",
            "TFG_SEMANTIC_RELEASE_TIER=strict_holdout",
            "TFG_SEMANTIC_STRICT_PROMOTION=1",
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


def promote(args: argparse.Namespace) -> dict[str, Any]:
    matrix_path = args.matrix.expanduser().resolve()
    training_path = args.training_manifest.expanduser().resolve()
    registration_path = args.registration_report.expanduser().resolve()
    corpus_manifest_path = args.corpus_manifest.expanduser().resolve()
    matrix = _load_object(matrix_path, "matrix")
    training = _load_object(training_path, "training manifest")
    registration = _load_object(registration_path, "registration report")
    corpus = _load_object(corpus_manifest_path, "corpus manifest")
    validate_release(
        matrix=matrix,
        model_name=args.model_name,
        require_clean_git=True,
    )
    _validate_loopback(args.endpoint)
    ollama_id, gguf_sha256, corpus_lineage = validate_provenance(
        matrix=matrix,
        training=training,
        registration=registration,
        corpus=corpus,
        model_name=args.model_name,
        corpus_manifest_path=corpus_manifest_path,
    )

    if args.execute:
        current_record = _model_record(args.model_name, _installed_model_records())
        if current_record is None or current_record[1] != ollama_id:
            raise PromotionError(
                f"Ollama model artifact changed after holdout: {args.model_name}"
            )

    env_path = args.env_file.expanduser().resolve()
    report_path = args.report.expanduser().resolve()
    env_content = _env_text(args)
    if args.execute:
        env_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = env_path.with_suffix(env_path.suffix + ".tmp")
        temporary.write_text(env_content, encoding="utf-8")
        os.replace(temporary, env_path)

    report = {
        "schema": PROMOTION_SCHEMA,
        "ok": True,
        "executed": args.execute,
        "model": args.model_name,
        "matrix": str(matrix_path),
        "matrix_sha256": _sha256(matrix_path),
        "training_manifest": str(training_path),
        "training_manifest_sha256": _sha256(training_path),
        "registration_report": str(registration_path),
        "registration_report_sha256": _sha256(registration_path),
        "corpus_manifest": str(corpus_manifest_path),
        "corpus_manifest_sha256": _sha256(corpus_manifest_path),
        "corpus_lineage": corpus_lineage,
        "ollama_model_id": ollama_id,
        "gguf_sha256": gguf_sha256,
        "training_source_commit": training.get("preflight", {})
        .get("git", {})
        .get("commit"),
        "evaluation_source_commit": matrix.get("source_snapshot", {})
        .get("git", {})
        .get("commit"),
        "env_file": str(env_path),
        "endpoint": args.endpoint,
        "keep_alive": args.keep_alive,
        "timeout_seconds": args.timeout_seconds,
        "execution_boundary": {
            "may_publish_ros": False,
            "may_call_task_manager": False,
            "may_generate_motion_command": False,
        },
    }
    if args.execute:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--training-manifest", type=Path, required=True)
    parser.add_argument(
        "--registration-report", type=Path, default=DEFAULT_REGISTRATION_REPORT
    )
    parser.add_argument("--corpus-manifest", type=Path, default=DEFAULT_CORPUS_MANIFEST)
    parser.add_argument("--model-name", required=True)
    parser.add_argument("--endpoint", default="http://127.0.0.1:11434/api/chat")
    parser.add_argument("--keep-alive", default="30m")
    parser.add_argument("--timeout-seconds", type=float, default=3.0)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--execute", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = promote(args)
    except (PromotionError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"schema": PROMOTION_SCHEMA, "ok": False, "error": str(exc)}))
        return 2
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
