#!/usr/bin/env python3
"""Persistently gate a semantic campaign through holdout and promotion.

The controller waits for the dev-only training campaign, consumes the frozen
test holdout exactly once, and activates only the exact artifact that passed.
It never publishes ROS commands and never calls a cloud backend.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")
SCHEMA = "tfg.semantic-release-controller.v1"
FINAL_ERROR = 2
TRANSIENT_ERROR = 75


class ReleaseError(RuntimeError):
    """A deterministic gate failed and automatic retries must stop."""


class TransientReleaseError(RuntimeError):
    """Infrastructure failed before a release decision and may be retried."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_object(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise ReleaseError(f"{label} not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReleaseError(f"invalid {label}: {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ReleaseError(f"{label} must be a JSON object: {path}")
    return payload


def _write_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _update_report(path: Path, report: dict[str, Any], **changes: Any) -> None:
    report.update(changes)
    report["updated_at"] = _utc_now()
    _write_atomic(path, report)


def _run_logged(command: list[str], *, log_path: Path) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as log:
        log.write(f"\n[{_utc_now()}] COMMAND {json.dumps(command)}\n")
        log.flush()
        return subprocess.run(
            command,
            cwd=REPO_ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=False,
        ).returncode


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
        raise TransientReleaseError(
            f"cannot read canonical Git HEAD: {result.stderr.strip()}"
        )
    return result.stdout.strip()


def require_clean_commit(expected_commit: str) -> None:
    if _git_commit() != expected_commit:
        raise ReleaseError(
            "canonical HEAD changed after development evaluation; holdout lineage is invalid"
        )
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
        raise TransientReleaseError(
            f"cannot inspect canonical Git state: {result.stderr.strip()}"
        )
    if result.stdout.strip():
        raise ReleaseError("canonical worktree is dirty; holdout is blocked")


def git_is_ancestor(ancestor: str, descendant: str) -> bool:
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", ancestor, descendant],
        cwd=REPO_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
        timeout=20,
    )
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    raise TransientReleaseError(
        "cannot verify training/evaluation Git ancestry: " + result.stderr.strip()
    )


def validate_dev_matrix(
    manifest: dict[str, Any], state_root: Path
) -> tuple[dict[str, Any], Path, str]:
    reference = manifest.get("matrix")
    if not isinstance(reference, dict):
        raise ReleaseError("completed campaign has no dev matrix")
    path = Path(str(reference.get("path") or state_root / "matrix-dev.json"))
    matrix = _load_object(path, "dev matrix")
    expected_sha = str(reference.get("sha256") or "")
    if not expected_sha or _sha256(path) != expected_sha:
        raise ReleaseError("dev matrix hash does not match campaign evidence")
    selected = matrix.get("selected_model")
    matrix_git = matrix.get("source_snapshot", {}).get("git", {})
    if (
        matrix.get("schema") != "tfg.semantic-model-matrix.v1"
        or matrix.get("split") != "dev"
        or matrix.get("holdout_consumed") is not False
        or matrix.get("source_drift") is not False
        or matrix.get("ok") is not True
        or not isinstance(selected, str)
        or not selected
        or not isinstance(matrix_git, dict)
        or not str(matrix_git.get("commit") or "")
        or matrix_git.get("dirty") is not False
    ):
        raise ReleaseError("no candidate passed every development gate")
    return matrix, path, selected


def select_profile(
    manifest: dict[str, Any], selected_model: str
) -> tuple[str, dict[str, Any]]:
    profiles = manifest.get("profiles")
    if not isinstance(profiles, dict):
        raise ReleaseError("campaign manifest has no profile evidence")
    matches = [
        (name, value)
        for name, value in profiles.items()
        if isinstance(value, dict) and value.get("model_name") == selected_model
    ]
    if len(matches) != 1:
        raise ReleaseError("selected model must map to exactly one trained profile")
    return matches[0]


def _resolve_reference(raw: object, *, relative_to: Path) -> Path:
    path = Path(str(raw or "")).expanduser()
    if not path.is_absolute():
        path = relative_to / path
    return path.resolve()


def load_evaluation_inputs(
    *,
    manifest: dict[str, Any],
    state_root: Path,
    dev_matrix_path: Path,
    selected_model: str,
) -> tuple[Path, Path, Path]:
    """Load the exact corpus sealed with the clean development evaluation."""

    contract_path = _resolve_reference(manifest.get("contract"), relative_to=state_root)
    contract = _load_object(contract_path, "evaluation campaign contract")
    expected_contract_hash = str(manifest.get("contract_sha256") or "")
    if not expected_contract_hash or _sha256(contract_path) != expected_contract_hash:
        raise ReleaseError("evaluation campaign contract hash changed")
    if (
        contract.get("schema") != "tfg.semantic-evaluation-campaign-contract.v1"
        or contract.get("campaign") != manifest.get("campaign")
        or contract.get("selected_model") != selected_model
        or contract.get("holdout_consumed") is not False
        or contract.get("dev_matrix_sha256") != _sha256(dev_matrix_path)
    ):
        raise ReleaseError("evaluation campaign contract is inconsistent")

    corpus_manifest_path = _resolve_reference(
        contract.get("corpus_manifest"), relative_to=contract_path.parent
    )
    corpus = _load_object(corpus_manifest_path, "sealed corpus manifest")
    expected_corpus_hash = str(contract.get("corpus_manifest_sha256") or "")
    if (
        not expected_corpus_hash
        or _sha256(corpus_manifest_path) != expected_corpus_hash
    ):
        raise ReleaseError("sealed corpus manifest hash changed")
    artifacts = corpus.get("artifacts")
    if not isinstance(artifacts, dict):
        raise ReleaseError("sealed corpus has no artifact map")

    resolved: dict[str, Path] = {}
    for key in ("dataset", "contexts"):
        path = _resolve_reference(
            artifacts.get(key), relative_to=corpus_manifest_path.parent
        )
        expected = str(artifacts.get(f"{key}_sha256") or "")
        if not path.is_file() or not expected or _sha256(path) != expected:
            raise ReleaseError(f"sealed corpus artifact changed: {key}")
        resolved[key] = path
    return corpus_manifest_path, resolved["dataset"], resolved["contexts"]


def _model_slug(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", model).strip("_")


def _validate_test_matrix(matrix: dict[str, Any], model: str) -> None:
    if (
        matrix.get("schema") != "tfg.semantic-model-matrix.v1"
        or matrix.get("split") != "test"
        or matrix.get("holdout_consumed") is not True
        or matrix.get("source_drift") is not False
    ):
        raise ReleaseError("test holdout evidence is invalid or contaminated")
    if matrix.get("ok") is not True or matrix.get("selected_model") != model:
        raise ReleaseError("candidate failed the frozen test holdout")


def run_holdout(
    *,
    state_root: Path,
    model: str,
    dev_matrix: dict[str, Any],
    dataset_path: Path,
    contexts_path: Path,
    report_path: Path,
    report: dict[str, Any],
) -> Path:
    matrix_path = state_root / "matrix-test.json"
    progress_path = state_root / "reports" / f"{_model_slug(model)}__test.progress.json"
    if matrix_path.is_file():
        matrix = _load_object(matrix_path, "test holdout matrix")
        _validate_test_matrix(matrix, model)
        return matrix_path
    if progress_path.is_file():
        raise ReleaseError(
            "interrupted holdout progress exists; automatic replay is forbidden"
        )
    max_p95_ms = float(
        dev_matrix.get("promotion_contract", {}).get("max_p95_ms", 4000.0)
    )
    command = [
        str(REPO_ROOT / ".venv" / "bin" / "python"),
        str(REPO_ROOT / "tools" / "run_semantic_model_matrix.py"),
        "--model",
        model,
        "--split",
        "test",
        "--allow-holdout",
        "--repetitions",
        "3",
        "--timeout-seconds",
        "8.0",
        "--max-p95-ms",
        str(max_p95_ms),
        "--dataset",
        str(dataset_path),
        "--contexts",
        str(contexts_path),
        "--output",
        str(matrix_path),
    ]
    _update_report(
        report_path,
        report,
        status="holdout_running",
        holdout_command=command,
        holdout_started_at=_utc_now(),
    )
    returncode = _run_logged(command, log_path=state_root / "matrix-test.log")
    if not matrix_path.is_file():
        if progress_path.is_file():
            raise ReleaseError(
                f"holdout stopped after partial evaluation (exit={returncode})"
            )
        raise TransientReleaseError(
            f"holdout failed before consuming a case (exit={returncode})"
        )
    matrix = _load_object(matrix_path, "test holdout matrix")
    _validate_test_matrix(matrix, model)
    _update_report(
        report_path,
        report,
        holdout_matrix=str(matrix_path),
        holdout_matrix_sha256=_sha256(matrix_path),
        holdout_finished_at=_utc_now(),
    )
    return matrix_path


def promote_and_smoke(
    *,
    state_root: Path,
    model: str,
    profile: dict[str, Any],
    matrix_path: Path,
    corpus_manifest_path: Path,
    report_path: Path,
    report: dict[str, Any],
) -> None:
    training = Path(str(profile.get("training_manifest") or ""))
    registration = Path(str(profile.get("registration_report") or ""))
    if not training.is_file() or not registration.is_file():
        raise ReleaseError("selected profile has incomplete provenance")
    command = [
        str(REPO_ROOT / "scripts" / "promote_semantic_model.sh"),
        "--matrix",
        str(matrix_path),
        "--training-manifest",
        str(training),
        "--registration-report",
        str(registration),
        "--corpus-manifest",
        str(corpus_manifest_path),
        "--model-name",
        model,
        "--execute",
    ]
    _update_report(
        report_path,
        report,
        status="promoting",
        promotion_command=command,
        promotion_started_at=_utc_now(),
    )
    if _run_logged(command, log_path=state_root / "promotion.log") != 0:
        raise ReleaseError("promotion command failed")
    promotion_path = REPO_ROOT / "var" / "semantic" / "model_promotion.json"
    promotion = _load_object(promotion_path, "promotion report")
    if (
        promotion.get("ok") is not True
        or promotion.get("executed") is not True
        or promotion.get("model") != model
        or promotion.get("matrix_sha256") != _sha256(matrix_path)
    ):
        raise ReleaseError("promotion report does not match the accepted holdout")
    smoke_results = []
    for script in (
        REPO_ROOT / "scripts" / "smoke_semantic_local_model_config.sh",
        REPO_ROOT / "scripts" / "smoke_semantic_local_model_live.sh",
    ):
        log_path = state_root / f"post-promotion-{script.stem}.log"
        returncode = _run_logged([str(script)], log_path=log_path)
        smoke_results.append(
            {"script": str(script), "returncode": returncode, "log": str(log_path)}
        )
        if returncode != 0:
            raise ReleaseError(f"post-promotion smoke failed: {script.name}")
    _update_report(
        report_path,
        report,
        status="promoted",
        ok=True,
        runtime_activated=True,
        promotion_report=str(promotion_path),
        promotion_report_sha256=_sha256(promotion_path),
        post_promotion_smokes=smoke_results,
        finished_at=_utc_now(),
    )


def wait_for_campaign(
    manifest_path: Path,
    report_path: Path,
    report: dict[str, Any],
    poll_seconds: float,
) -> dict[str, Any]:
    last_status = None
    while True:
        if not manifest_path.is_file():
            status = "missing"
        else:
            manifest = _load_object(manifest_path, "campaign manifest")
            status = str(manifest.get("status") or "unknown")
            if status == "complete":
                if manifest.get("ok") is not True:
                    raise ReleaseError("campaign completed without valid evidence")
                _update_report(
                    report_path,
                    report,
                    status="campaign_complete",
                    campaign_status="complete",
                )
                return manifest
            if status == "failed":
                raise ReleaseError(
                    f"campaign ended as {status}: {manifest.get('error') or 'unknown'}"
                )
            if status == "interrupted":
                raise TransientReleaseError(
                    "campaign was interrupted before release evaluation: "
                    f"{manifest.get('error') or 'unknown'}"
                )
        if status != last_status:
            _update_report(
                report_path,
                report,
                status="waiting_for_campaign",
                campaign_status=status,
                error=None,
                finished_at=None,
                retryable=True,
            )
            last_status = status
        time.sleep(poll_seconds)


def execute(campaign: str, *, poll_seconds: float) -> int:
    state_root = REPO_ROOT / "var" / "semantic" / "campaigns" / campaign
    state_root.mkdir(parents=True, exist_ok=True)
    report_path = state_root / "release-controller.json"
    report = (
        _load_object(report_path, "release controller report")
        if report_path.is_file()
        else {
            "schema": SCHEMA,
            "campaign": campaign,
            "created_at": _utc_now(),
            "ok": False,
            "runtime_activated": False,
        }
    )
    if report.get("status") == "promoted" and report.get("ok") is True:
        return 0
    manifest = wait_for_campaign(
        state_root / "campaign_manifest.json",
        report_path,
        report,
        poll_seconds,
    )
    dev_matrix, dev_path, model = validate_dev_matrix(manifest, state_root)
    profile_name, profile = select_profile(manifest, model)
    corpus_manifest_path, dataset_path, contexts_path = load_evaluation_inputs(
        manifest=manifest,
        state_root=state_root,
        dev_matrix_path=dev_path,
        selected_model=model,
    )
    training = _load_object(
        Path(str(profile.get("training_manifest") or "")), "training manifest"
    )
    training_commit = str(
        training.get("preflight", {}).get("git", {}).get("commit") or ""
    )
    if not training_commit:
        raise ReleaseError("training manifest has no source commit")
    evaluation_commit = str(
        dev_matrix.get("source_snapshot", {}).get("git", {}).get("commit") or ""
    )
    if not evaluation_commit:
        raise ReleaseError("dev matrix has no clean evaluation source commit")
    if not git_is_ancestor(training_commit, evaluation_commit):
        raise ReleaseError(
            "evaluation source must descend from the model training source"
        )
    require_clean_commit(evaluation_commit)
    _update_report(
        report_path,
        report,
        status="ready_for_holdout",
        selected_model=model,
        selected_profile=profile_name,
        source_commit=evaluation_commit,
        training_source_commit=training_commit,
        evaluation_source_commit=evaluation_commit,
        dev_matrix=str(dev_path),
        dev_matrix_sha256=_sha256(dev_path),
    )
    test_path = run_holdout(
        state_root=state_root,
        model=model,
        dev_matrix=dev_matrix,
        dataset_path=dataset_path,
        contexts_path=contexts_path,
        report_path=report_path,
        report=report,
    )
    require_clean_commit(evaluation_commit)
    promote_and_smoke(
        state_root=state_root,
        model=model,
        profile=profile,
        matrix_path=test_path,
        corpus_manifest_path=corpus_manifest_path,
        report_path=report_path,
        report=report,
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign")
    parser.add_argument("--poll-seconds", type=float, default=30.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if CAMPAIGN_RE.fullmatch(args.campaign) is None or args.poll_seconds <= 0:
        print("invalid campaign name or poll interval", file=sys.stderr)
        return FINAL_ERROR
    state_root = REPO_ROOT / "var" / "semantic" / "campaigns" / args.campaign
    state_root.mkdir(parents=True, exist_ok=True)
    lock_path = state_root / "release-controller.lock"
    report_path = state_root / "release-controller.json"
    with lock_path.open("w", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("another release controller owns this campaign", file=sys.stderr)
            return FINAL_ERROR
        lock.write(f"pid={os.getpid()} started={_utc_now()}\n")
        lock.flush()
        try:
            return execute(args.campaign, poll_seconds=args.poll_seconds)
        except KeyboardInterrupt:
            return 130
        except (ReleaseError, TransientReleaseError) as exc:
            retry = isinstance(exc, TransientReleaseError)
            report = (
                _load_object(report_path, "release controller report")
                if report_path.is_file()
                else {"schema": SCHEMA, "campaign": args.campaign}
            )
            _update_report(
                report_path,
                report,
                status="retry_pending" if retry else "blocked",
                ok=False,
                runtime_activated=False,
                retryable=retry,
                error=str(exc),
                finished_at=None if retry else _utc_now(),
            )
            print(f"[{'RETRY' if retry else 'BLOCKED'}] {exc}", file=sys.stderr)
            return TRANSIENT_ERROR if retry else FINAL_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
