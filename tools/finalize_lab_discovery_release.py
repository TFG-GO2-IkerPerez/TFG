#!/usr/bin/env python3
"""Finalize persistent evidence for the complete lab_discovery product smoke."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
REPORT_SCHEMA = "tfg.lab-discovery-release.v1"
REQUIRED_CHECKS = (
    "orbital_inventory_ready_without_turn",
    "explore_environment_completed",
    "duplicate_disambiguation",
    "visual_target_navigation",
    "final_stop_cleaned_processes",
)


class ReleaseEvidenceError(ValueError):
    """Raised when release evidence is missing or malformed."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_snapshot(repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_root,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=repo_root,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return {
        "commit": commit.stdout.strip() or None,
        "dirty": bool(status.stdout.strip()),
    }


def _load_object(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise ReleaseEvidenceError(f"{label} not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ReleaseEvidenceError(f"{label} is not valid JSON: {path}") from exc
    if not isinstance(payload, dict):
        raise ReleaseEvidenceError(f"{label} must be a JSON object: {path}")
    return payload


def build_release_report(
    *,
    summary: dict[str, Any],
    summary_path: Path,
    smoke_log: Path,
    smoke_exit_code: int,
    start_git: dict[str, Any],
    ending_git: dict[str, Any],
) -> dict[str, Any]:
    if not smoke_log.is_file():
        raise ReleaseEvidenceError(f"smoke log not found: {smoke_log}")
    checks = summary.get("checks")
    checks = checks if isinstance(checks, dict) else {}
    check_statuses = {
        name: str((checks.get(name) or {}).get("status") or "MISSING")
        for name in REQUIRED_CHECKS
    }
    failures: list[str] = []
    if smoke_exit_code != 0:
        failures.append(f"smoke_exit_code={smoke_exit_code}")
    if summary.get("status") != "PASS":
        failures.append(f"summary_status={summary.get('status')}")
    failures.extend(
        f"{name}={status}"
        for name, status in check_statuses.items()
        if status != "PASS"
    )
    if start_git.get("dirty") is not False:
        failures.append("git_dirty_at_start")
    if ending_git.get("dirty") is not False:
        failures.append("git_dirty_at_end")
    if start_git.get("commit") != ending_git.get("commit"):
        failures.append("git_commit_changed")

    return {
        "schema": REPORT_SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ok": not failures,
        "status": "PASS" if not failures else "FAIL",
        "scenario": "lab_discovery",
        "backend": "mock",
        "target_mode": "SIMULATION",
        "smoke_exit_code": smoke_exit_code,
        "required_checks": check_statuses,
        "failures": failures,
        "summary": {
            "path": str(summary_path.resolve()),
            "sha256": _sha256(summary_path),
            "status": summary.get("status"),
        },
        "smoke_log": {
            "path": str(smoke_log.resolve()),
            "sha256": _sha256(smoke_log),
            "size_bytes": smoke_log.stat().st_size,
        },
        "source": {"start_git": start_git, "ending_git": ending_git},
        "safety_boundary": {
            "real_motion_enabled": False,
            "ros_localhost_only": True,
            "cloud_required": False,
        },
    }


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--smoke-log", type=Path, required=True)
    parser.add_argument("--smoke-exit-code", type=int, required=True)
    parser.add_argument("--start-commit", required=True)
    parser.add_argument("--start-dirty", choices=("0", "1"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--latest", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        summary_path = args.summary.expanduser().resolve()
        smoke_log = args.smoke_log.expanduser().resolve()
        summary = _load_object(summary_path, "evidence summary")
        report = build_release_report(
            summary=summary,
            summary_path=summary_path,
            smoke_log=smoke_log,
            smoke_exit_code=args.smoke_exit_code,
            start_git={
                "commit": args.start_commit,
                "dirty": args.start_dirty == "1",
            },
            ending_git=_git_snapshot(),
        )
        _write_json_atomic(args.output.expanduser().resolve(), report)
        _write_json_atomic(args.latest.expanduser().resolve(), report)
    except (OSError, ReleaseEvidenceError) as exc:
        print(
            json.dumps({"schema": REPORT_SCHEMA, "ok": False, "error": str(exc)}),
            file=sys.stderr,
        )
        return 2
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
