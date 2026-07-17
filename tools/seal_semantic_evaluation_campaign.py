#!/usr/bin/env python3
"""Seal a clean dev evaluation around an existing trained semantic artifact."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timezone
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
CAMPAIGN_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")
SCHEMA = "tfg.semantic-evaluation-campaign.v1"
CONTRACT_SCHEMA = "tfg.semantic-evaluation-campaign-contract.v1"


class EvaluationCampaignError(ValueError):
    pass


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_object(path: Path, label: str) -> dict[str, Any]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise EvaluationCampaignError(f"{label} not found: {resolved}")
    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EvaluationCampaignError(f"invalid {label}: {resolved}: {exc}") from exc
    if not isinstance(payload, dict):
        raise EvaluationCampaignError(f"{label} must be a JSON object")
    return payload


def _write_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _git_commit() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPO_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=15,
    )
    if result.returncode != 0:
        raise EvaluationCampaignError(f"cannot read Git HEAD: {result.stderr.strip()}")
    return result.stdout.strip()


def _git_clean() -> bool:
    result = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=REPO_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=20,
    )
    if result.returncode != 0:
        raise EvaluationCampaignError(
            f"cannot inspect Git state: {result.stderr.strip()}"
        )
    return not bool(result.stdout.strip())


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


def build_evaluation_campaign(
    *,
    campaign: str,
    source_manifest_path: Path,
    matrix_path: Path,
    corpus_manifest_path: Path,
    current_commit: str,
    current_clean: bool,
    is_ancestor: Callable[[str, str], bool] = _git_is_ancestor,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if CAMPAIGN_RE.fullmatch(campaign) is None:
        raise EvaluationCampaignError("invalid campaign name")
    if not current_commit or not current_clean:
        raise EvaluationCampaignError("evaluation campaign requires a clean Git commit")

    source_manifest_path = source_manifest_path.expanduser().resolve()
    matrix_path = matrix_path.expanduser().resolve()
    corpus_manifest_path = corpus_manifest_path.expanduser().resolve()
    source = _load_object(source_manifest_path, "source campaign manifest")
    matrix = _load_object(matrix_path, "dev matrix")
    corpus = _load_object(corpus_manifest_path, "corpus manifest")

    if source.get("status") != "complete" or source.get("ok") is not True:
        raise EvaluationCampaignError("source training campaign is not complete")
    selected_model = str(matrix.get("selected_model") or "")
    matrix_git = matrix.get("source_snapshot", {}).get("git", {})
    if (
        matrix.get("schema") != "tfg.semantic-model-matrix.v1"
        or matrix.get("split") != "dev"
        or matrix.get("holdout_consumed") is not False
        or matrix.get("source_drift") is not False
        or matrix.get("ok") is not True
        or not selected_model
        or not isinstance(matrix_git, dict)
        or matrix_git.get("dirty") is not False
        or matrix_git.get("commit") != current_commit
    ):
        raise EvaluationCampaignError("dev matrix is not a clean passing evaluation")

    profiles = source.get("profiles")
    profiles = profiles if isinstance(profiles, dict) else {}
    matches = [
        (name, value)
        for name, value in profiles.items()
        if isinstance(value, dict) and value.get("model_name") == selected_model
    ]
    if len(matches) != 1:
        raise EvaluationCampaignError(
            "selected model must map to one source training profile"
        )
    profile_name, profile = matches[0]
    training_path = Path(str(profile.get("training_manifest") or "")).resolve()
    registration_path = Path(str(profile.get("registration_report") or "")).resolve()
    training = _load_object(training_path, "training manifest")
    registration = _load_object(registration_path, "registration report")
    training_commit = str(
        training.get("preflight", {}).get("git", {}).get("commit") or ""
    )
    if (
        training.get("ok") is not True
        or training.get("source_drift") is not False
        or not training_commit
        or not is_ancestor(training_commit, current_commit)
    ):
        raise EvaluationCampaignError(
            "evaluation commit must descend from clean training evidence"
        )

    expected_corpus_hash = str(
        training.get("preflight", {}).get("corpus_manifest_sha256") or ""
    )
    try:
        corpus_lineage = validate_frozen_corpus_lineage(
            corpus_manifest_path=corpus_manifest_path,
            corpus=corpus,
            expected_training_manifest_sha256=expected_corpus_hash,
        )
    except CorpusLineageError as exc:
        raise EvaluationCampaignError(f"dev corpus lineage is invalid: {exc}") from exc
    artifacts = corpus.get("artifacts")
    artifacts = artifacts if isinstance(artifacts, dict) else {}
    dev_cases = int(
        corpus.get("audit", {}).get("counts", {}).get("split", {}).get("dev", 0)
    )
    repetitions = int(matrix.get("repetitions", 0))
    if (
        matrix.get("dataset_sha256") != artifacts.get("dataset_sha256")
        or matrix.get("contexts_sha256") != artifacts.get("contexts_sha256")
        or dev_cases <= 0
        or repetitions <= 0
        or int(matrix.get("cases_per_model", 0)) != dev_cases * repetitions
    ):
        raise EvaluationCampaignError("dev matrix does not match the frozen corpus")

    if (
        registration.get("ok") is not True
        or registration.get("registration_executed") is not True
        or registration.get("model_name") != selected_model
    ):
        raise EvaluationCampaignError("source model registration is incomplete")
    measured_models = matrix.get("models")
    measured_models = measured_models if isinstance(measured_models, list) else []
    measured = next(
        (
            item
            for item in measured_models
            if isinstance(item, dict) and item.get("model") == selected_model
        ),
        None,
    )
    if (
        measured is None
        or measured.get("gate", {}).get("passed") is not True
        or measured.get("model_drift") is not False
        or measured.get("ollama_model_id") != registration.get("ollama_model_id")
    ):
        raise EvaluationCampaignError("dev matrix measured a different model artifact")

    now = _utc_now()
    contract = {
        "schema": CONTRACT_SCHEMA,
        "campaign": campaign,
        "source_campaign": source.get("campaign"),
        "source_campaign_manifest": str(source_manifest_path),
        "source_campaign_manifest_sha256": _sha256(source_manifest_path),
        "training_source_commit": training_commit,
        "evaluation_source_commit": current_commit,
        "training_manifest": str(training_path),
        "training_manifest_sha256": _sha256(training_path),
        "registration_report": str(registration_path),
        "registration_report_sha256": _sha256(registration_path),
        "dev_matrix": str(matrix_path),
        "dev_matrix_sha256": _sha256(matrix_path),
        "selected_model": selected_model,
        "ollama_model_id": registration.get("ollama_model_id"),
        "corpus_manifest": str(corpus_manifest_path),
        "corpus_manifest_sha256": _sha256(corpus_manifest_path),
        "corpus_lineage": corpus_lineage,
        "holdout_consumed": False,
        "created_at": now,
    }
    manifest = {
        "schema": SCHEMA,
        "campaign": campaign,
        "created_at": now,
        "updated_at": now,
        "finished_at": now,
        "status": "complete",
        "ok": True,
        "error": None,
        "holdout_consumed": False,
        "runtime_activated": False,
        "mode": "evaluation_only_existing_artifact",
        "derived_from": {
            "campaign": source.get("campaign"),
            "manifest": str(source_manifest_path),
            "manifest_sha256": _sha256(source_manifest_path),
            "training_source_commit": training_commit,
            "evaluation_source_commit": current_commit,
        },
        "profiles": {profile_name: profile},
        "matrix": {
            "path": str(matrix_path),
            "sha256": _sha256(matrix_path),
            "dev_gate_passed": True,
            "selected_model": selected_model,
            "provisional_leader": selected_model,
            "ranking": [selected_model],
            "corpus_lineage": corpus_lineage,
        },
    }
    return contract, manifest


def seal_campaign(
    *,
    campaign: str,
    source_manifest_path: Path,
    matrix_path: Path,
    corpus_manifest_path: Path,
    state_root: Path,
) -> dict[str, Any]:
    state_root = state_root.expanduser().resolve()
    matrix_path = matrix_path.expanduser().resolve()
    if matrix_path.parent != state_root:
        raise EvaluationCampaignError("dev matrix must live in the target state root")
    for name in (
        "campaign_manifest.json",
        "matrix-test.json",
        "release-controller.json",
    ):
        if (state_root / name).exists():
            raise EvaluationCampaignError(f"target campaign already contains {name}")
    contract, manifest = build_evaluation_campaign(
        campaign=campaign,
        source_manifest_path=source_manifest_path,
        matrix_path=matrix_path,
        corpus_manifest_path=corpus_manifest_path,
        current_commit=_git_commit(),
        current_clean=_git_clean(),
    )
    contract_path = state_root / "campaign_contract.json"
    manifest_path = state_root / "campaign_manifest.json"
    _write_atomic(contract_path, contract)
    manifest["contract"] = str(contract_path)
    manifest["contract_sha256"] = _sha256(contract_path)
    _write_atomic(manifest_path, manifest)
    return manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", required=True)
    parser.add_argument("--source-campaign", required=True)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument(
        "--corpus-manifest",
        type=Path,
        default=REPO_ROOT / "var" / "semantic" / "corpus" / "manifest.json",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    source_manifest = (
        REPO_ROOT
        / "var"
        / "semantic"
        / "campaigns"
        / args.source_campaign
        / "campaign_manifest.json"
    )
    state_root = REPO_ROOT / "var" / "semantic" / "campaigns" / args.campaign
    try:
        manifest = seal_campaign(
            campaign=args.campaign,
            source_manifest_path=source_manifest,
            matrix_path=args.matrix,
            corpus_manifest_path=args.corpus_manifest,
            state_root=state_root,
        )
    except (EvaluationCampaignError, OSError) as exc:
        print(json.dumps({"schema": SCHEMA, "ok": False, "error": str(exc)}))
        return 2
    print(json.dumps(manifest, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
