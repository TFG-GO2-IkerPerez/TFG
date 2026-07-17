#!/usr/bin/env python3
"""Evaluate and release an existing semantic artifact without retraining it."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from seal_semantic_evaluation_campaign import (
    EvaluationCampaignError,
    seal_campaign,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")
SCHEMA = "tfg.semantic-existing-artifact-release.v1"
FINAL_ERROR = 2
TRANSIENT_ERROR = 75


class FinalEvaluationError(RuntimeError):
    """A deterministic evidence or semantic gate failed."""


class TransientEvaluationError(RuntimeError):
    """Infrastructure failed before a final evaluation decision."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_object(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise FinalEvaluationError(f"{label} not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FinalEvaluationError(f"invalid {label}: {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise FinalEvaluationError(f"{label} must be a JSON object: {path}")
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


def _git_snapshot() -> tuple[str, bool]:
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
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=REPO_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=20,
    )
    if commit.returncode != 0 or status.returncode != 0:
        raise TransientEvaluationError("cannot inspect canonical Git state")
    return commit.stdout.strip(), not bool(status.stdout.strip())


def _resolve_artifacts(corpus_manifest: Path) -> tuple[Path, Path]:
    corpus = _load_object(corpus_manifest, "corpus manifest")
    artifacts = corpus.get("artifacts")
    if not isinstance(artifacts, dict):
        raise FinalEvaluationError("corpus manifest has no artifact map")
    resolved: dict[str, Path] = {}
    for name in ("dataset", "contexts"):
        path = Path(str(artifacts.get(name) or "")).expanduser()
        if not path.is_absolute():
            path = corpus_manifest.parent / path
        path = path.resolve()
        expected = str(artifacts.get(f"{name}_sha256") or "")
        if not path.is_file() or not expected or _sha256(path) != expected:
            raise FinalEvaluationError(f"frozen corpus artifact changed: {name}")
        resolved[name] = path
    return resolved["dataset"], resolved["contexts"]


def passing_dev_matrix(
    matrix: dict[str, Any], *, model: str, evaluation_commit: str
) -> bool:
    git_snapshot = matrix.get("source_snapshot", {}).get("git", {})
    return bool(
        matrix.get("schema") == "tfg.semantic-model-matrix.v1"
        and matrix.get("split") == "dev"
        and matrix.get("holdout_consumed") is False
        and matrix.get("source_drift") is False
        and matrix.get("ok") is True
        and matrix.get("selected_model") == model
        and isinstance(git_snapshot, dict)
        and git_snapshot.get("commit") == evaluation_commit
        and git_snapshot.get("dirty") is False
    )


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


def _archive_interrupted_dev(state_root: Path) -> None:
    reports = state_root / "reports"
    if not reports.exists():
        return
    attempt = state_root / "dev-attempts" / f"{_timestamp()}-interrupted"
    attempt.mkdir(parents=True, exist_ok=False)
    shutil.move(str(reports), str(attempt / "reports"))


def _run_dev(
    *,
    state_root: Path,
    model: str,
    dataset: Path,
    contexts: Path,
    repetitions: int,
    timeout_seconds: float,
    max_p95_ms: float,
    evaluation_commit: str,
    report_path: Path,
    report: dict[str, Any],
) -> Path:
    matrix_path = state_root / "matrix-dev.json"
    if matrix_path.is_file():
        matrix = _load_object(matrix_path, "development matrix")
        if passing_dev_matrix(matrix, model=model, evaluation_commit=evaluation_commit):
            return matrix_path
        raise FinalEvaluationError("existing development matrix failed a release gate")

    _archive_interrupted_dev(state_root)
    command = [
        str(REPO_ROOT / ".venv" / "bin" / "python"),
        str(REPO_ROOT / "tools" / "run_semantic_model_matrix.py"),
        "--model",
        model,
        "--split",
        "dev",
        "--repetitions",
        str(repetitions),
        "--timeout-seconds",
        str(timeout_seconds),
        "--max-p95-ms",
        str(max_p95_ms),
        "--dataset",
        str(dataset),
        "--contexts",
        str(contexts),
        "--output",
        str(matrix_path),
    ]
    _update_report(
        report_path,
        report,
        status="dev_running",
        dev_command=command,
        dev_started_at=_utc_now(),
    )
    returncode = _run_logged(command, log_path=state_root / "matrix-dev.log")
    if not matrix_path.is_file():
        raise TransientEvaluationError(
            f"development evaluation ended before producing evidence (exit={returncode})"
        )
    matrix = _load_object(matrix_path, "development matrix")
    if not passing_dev_matrix(matrix, model=model, evaluation_commit=evaluation_commit):
        raise FinalEvaluationError("candidate failed the complete development matrix")
    _update_report(
        report_path,
        report,
        dev_finished_at=_utc_now(),
        dev_matrix=str(matrix_path),
        dev_matrix_sha256=_sha256(matrix_path),
    )
    return matrix_path


def _run_release(campaign: str, state_root: Path) -> int:
    command = [
        str(REPO_ROOT / ".venv" / "bin" / "python"),
        str(REPO_ROOT / "tools" / "run_semantic_release_controller.py"),
        campaign,
    ]
    return _run_logged(command, log_path=state_root / "evaluation-release.log")


def run(args: argparse.Namespace) -> int:
    if CAMPAIGN_RE.fullmatch(args.campaign) is None:
        raise FinalEvaluationError("invalid target campaign name")
    if CAMPAIGN_RE.fullmatch(args.source_campaign) is None:
        raise FinalEvaluationError("invalid source campaign name")
    if args.repetitions < 2:
        raise FinalEvaluationError("development evaluation requires two repetitions")

    state_root = REPO_ROOT / "var" / "semantic" / "campaigns" / args.campaign
    state_root.mkdir(parents=True, exist_ok=True)
    report_path = state_root / "evaluation-controller.json"
    report = (
        _load_object(report_path, "evaluation controller report")
        if report_path.is_file()
        else {
            "schema": SCHEMA,
            "campaign": args.campaign,
            "source_campaign": args.source_campaign,
            "model": args.model,
            "created_at": _utc_now(),
            "ok": False,
            "status": "starting",
        }
    )
    lock_path = state_root / "evaluation-controller.lock"
    with lock_path.open("a+") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise TransientEvaluationError(
                "evaluation controller is already active"
            ) from exc

        commit, clean = _git_snapshot()
        if commit != args.evaluation_commit or not clean:
            raise FinalEvaluationError(
                "canonical checkout no longer matches the clean evaluation commit"
            )
        corpus_manifest = args.corpus_manifest.expanduser().resolve()
        dataset, contexts = _resolve_artifacts(corpus_manifest)
        source_manifest = (
            REPO_ROOT
            / "var"
            / "semantic"
            / "campaigns"
            / args.source_campaign
            / "campaign_manifest.json"
        )
        _load_object(source_manifest, "source campaign manifest")

        manifest_path = state_root / "campaign_manifest.json"
        if not manifest_path.is_file():
            matrix_path = _run_dev(
                state_root=state_root,
                model=args.model,
                dataset=dataset,
                contexts=contexts,
                repetitions=args.repetitions,
                timeout_seconds=args.timeout_seconds,
                max_p95_ms=args.max_p95_ms,
                evaluation_commit=args.evaluation_commit,
                report_path=report_path,
                report=report,
            )
            _update_report(report_path, report, status="sealing_dev_evidence")
            try:
                seal_campaign(
                    campaign=args.campaign,
                    source_manifest_path=source_manifest,
                    matrix_path=matrix_path,
                    corpus_manifest_path=corpus_manifest,
                    state_root=state_root,
                )
            except EvaluationCampaignError as exc:
                raise FinalEvaluationError(str(exc)) from exc

        _update_report(report_path, report, status="release_running")
        release_code = _run_release(args.campaign, state_root)
        release_path = state_root / "release-controller.json"
        release = (
            _load_object(release_path, "release controller report")
            if release_path.is_file()
            else {}
        )
        release_status = str(release.get("status") or "unknown")
        if release_code == 0 and release_status == "promoted":
            _update_report(
                report_path,
                report,
                status="promoted",
                ok=True,
                release_controller=str(release_path),
                finished_at=_utc_now(),
            )
            return 0
        if release_code == TRANSIENT_ERROR:
            raise TransientEvaluationError(
                "release controller reported a transient failure"
            )
        _update_report(
            report_path,
            report,
            status="release_blocked",
            ok=False,
            error=str(release.get("error") or "release gate failed"),
            release_controller=str(release_path),
            finished_at=_utc_now(),
        )
        return FINAL_ERROR


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", required=True)
    parser.add_argument("--source-campaign", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--corpus-manifest", type=Path, required=True)
    parser.add_argument("--evaluation-commit", required=True)
    parser.add_argument("--repetitions", type=int, default=2)
    parser.add_argument("--timeout-seconds", type=float, default=8.0)
    parser.add_argument("--max-p95-ms", type=float, default=4000.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    state_root = REPO_ROOT / "var" / "semantic" / "campaigns" / args.campaign
    report_path = state_root / "evaluation-controller.json"
    try:
        return run(args)
    except FinalEvaluationError as exc:
        report = {
            "schema": SCHEMA,
            "campaign": args.campaign,
            "source_campaign": args.source_campaign,
            "model": args.model,
            "status": "dev_blocked",
            "ok": False,
            "error": str(exc),
            "updated_at": _utc_now(),
            "finished_at": _utc_now(),
        }
        _write_atomic(report_path, report)
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
        return FINAL_ERROR
    except (TransientEvaluationError, OSError, subprocess.SubprocessError) as exc:
        report = {
            "schema": SCHEMA,
            "campaign": args.campaign,
            "source_campaign": args.source_campaign,
            "model": args.model,
            "status": "retry_pending",
            "ok": False,
            "error": str(exc),
            "updated_at": _utc_now(),
        }
        _write_atomic(report_path, report)
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
        return TRANSIENT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
