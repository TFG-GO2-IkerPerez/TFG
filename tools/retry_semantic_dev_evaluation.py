#!/usr/bin/env python3
"""Archive a transiently broken DEV matrix and make its campaign resumable."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


CAMPAIGN_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")
CAMPAIGN_SCHEMA = "tfg.semantic-training-campaign.v1"
MATRIX_SCHEMA = "tfg.semantic-model-matrix.v1"
TRANSIENT_MARKERS = (
    "connection refused",
    "connection reset",
    "remote end closed",
    "timed out",
    "timeout",
    "http error 500",
    "temporarily unavailable",
    "unexpected eof",
)


class DevRetryError(RuntimeError):
    pass


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DevRetryError(f"invalid {label}: {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise DevRetryError(f"invalid {label}: expected object")
    return value


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_atomic(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def _transient_failure_summary(matrix: dict[str, Any]) -> dict[str, int | float]:
    cases = 0
    fallback_count = 0
    transient_count = 0
    for model in matrix.get("models") or []:
        if not isinstance(model, dict):
            continue
        report = model.get("report") or {}
        if not isinstance(report, dict):
            continue
        cases += int(report.get("cases") or 0)
        backend_counts = report.get("backend_counts") or {}
        if isinstance(backend_counts, dict):
            fallback_count += int(backend_counts.get("rules_fallback") or 0)
        for failure in report.get("failures") or []:
            if not isinstance(failure, dict):
                continue
            provider = failure.get("provider") or {}
            if not isinstance(provider, dict):
                continue
            reason = str(provider.get("fallback") or "").lower()
            if reason.startswith("local_model_request_failed:") and any(
                marker in reason for marker in TRANSIENT_MARKERS
            ):
                transient_count += 1
    ratio = transient_count / fallback_count if fallback_count else 0.0
    return {
        "cases": cases,
        "rules_fallback": fallback_count,
        "transient_local_failures": transient_count,
        "transient_ratio": round(ratio, 6),
    }


def _validate_retryable(
    manifest: dict[str, Any], matrix: dict[str, Any], state_root: Path
) -> dict[str, int | float]:
    if manifest.get("schema") != CAMPAIGN_SCHEMA:
        raise DevRetryError("campaign manifest schema is not supported")
    if manifest.get("status") != "complete" or manifest.get("ok") is not True:
        raise DevRetryError("campaign is not a completed DEV evaluation")
    if manifest.get("holdout_consumed") is not False:
        raise DevRetryError("holdout was consumed; DEV retry is forbidden")
    if manifest.get("runtime_activated") is not False:
        raise DevRetryError("runtime is already activated; DEV retry is forbidden")
    if (state_root / "matrix-test.json").exists():
        raise DevRetryError("test holdout evidence exists; DEV retry is forbidden")
    if (
        matrix.get("schema") != MATRIX_SCHEMA
        or matrix.get("split") != "dev"
        or matrix.get("holdout_consumed") is not False
        or matrix.get("ok") is not False
        or matrix.get("selected_model") is not None
    ):
        raise DevRetryError("DEV matrix is not an unaccepted pre-holdout result")
    summary = _transient_failure_summary(matrix)
    cases = int(summary["cases"])
    fallback_count = int(summary["rules_fallback"])
    transient_count = int(summary["transient_local_failures"])
    minimum = max(10, round(cases * 0.05))
    if fallback_count < minimum or transient_count < minimum:
        raise DevRetryError("DEV failure is not dominated by backend availability")
    if float(summary["transient_ratio"]) < 0.9:
        raise DevRetryError("too many fallbacks are non-transient; retry is unsafe")
    return summary


def prepare_retry(*, repo_root: Path, campaign: str) -> dict[str, Any]:
    repo_root = repo_root.expanduser().resolve()
    if CAMPAIGN_RE.fullmatch(campaign) is None:
        raise DevRetryError("invalid campaign name")
    state_root = repo_root / "var" / "semantic" / "campaigns" / campaign
    manifest_path = state_root / "campaign_manifest.json"
    matrix_path = state_root / "matrix-dev.json"
    manifest = _load(manifest_path, "campaign manifest")
    matrix = _load(matrix_path, "DEV matrix")
    summary = _validate_retryable(manifest, matrix, state_root)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    archive = state_root / "dev-attempts" / f"{timestamp}-infrastructure-failed"
    if archive.exists():
        raise DevRetryError(f"archive already exists: {archive}")
    archive.mkdir(parents=True, mode=0o700)

    candidates = [
        matrix_path,
        state_root / "matrix-dev.log",
        state_root / "release-controller.json",
    ]
    reports = state_root / "reports"
    if reports.is_dir():
        candidates.extend(sorted(reports.glob("*__dev*")))
    artifacts: list[dict[str, Any]] = []
    for source in candidates:
        if not source.is_file():
            continue
        target = archive / source.name
        shutil.copy2(source, target)
        artifacts.append(
            {"source": str(source), "archive": str(target), "sha256": _sha256(target)}
        )

    recovery = {
        "schema": "tfg.semantic-dev-retry.v1",
        "campaign": campaign,
        "created_at": _utc_now(),
        "reason": "transient_local_backend_availability",
        "summary": summary,
        "artifacts": artifacts,
        "holdout_consumed": False,
    }
    _write_atomic(archive / "recovery.json", recovery)

    attempts = manifest.setdefault("dev_attempts", [])
    if not isinstance(attempts, list):
        raise DevRetryError("campaign dev_attempts field is invalid")
    attempts.append(
        {
            "archived_at": recovery["created_at"],
            "archive": str(archive),
            "reason": recovery["reason"],
            "summary": summary,
        }
    )
    manifest.update(
        {
            "status": "retry_pending",
            "ok": False,
            "error": "transient_dev_infrastructure_retry_pending",
            "matrix": None,
            "finished_at": None,
            "holdout_consumed": False,
            "runtime_activated": False,
        }
    )
    _write_atomic(manifest_path, manifest)

    for source in candidates:
        if source.is_file():
            source.unlink()
    return recovery


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", required=True)
    parser.add_argument(
        "--repo-root", type=Path, default=Path(__file__).resolve().parents[1]
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = prepare_retry(repo_root=args.repo_root, campaign=args.campaign)
    except (DevRetryError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2
    print(json.dumps({"ok": True, **result}, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
