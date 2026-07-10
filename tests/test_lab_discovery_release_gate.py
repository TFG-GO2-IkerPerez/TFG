from __future__ import annotations

import json
from pathlib import Path

from tools.finalize_lab_discovery_release import (
    REQUIRED_CHECKS,
    build_release_report,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "validate_lab_discovery_release.sh"
SMOKE_SCRIPT = REPO_ROOT / "scripts" / "smoke_lab_discovery_hri.sh"


def _summary(path: Path, *, status: str = "PASS") -> dict[str, object]:
    payload: dict[str, object] = {
        "status": status,
        "checks": {name: {"status": "PASS"} for name in REQUIRED_CHECKS},
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return payload


def test_release_report_requires_every_hri_and_cleanup_check(tmp_path: Path) -> None:
    summary_path = tmp_path / "summary.json"
    smoke_log = tmp_path / "smoke.log"
    smoke_log.write_text("[PASS] complete\n", encoding="utf-8")
    summary = _summary(summary_path)
    git = {"commit": "abc", "dirty": False}

    report = build_release_report(
        summary=summary,
        summary_path=summary_path,
        smoke_log=smoke_log,
        smoke_exit_code=0,
        start_git=git,
        ending_git=git,
    )

    assert report["status"] == "PASS"
    assert report["failures"] == []
    assert report["safety_boundary"] == {
        "real_motion_enabled": False,
        "ros_localhost_only": True,
        "cloud_required": False,
    }


def test_release_report_fails_closed_on_missing_check_exit_or_source_drift(
    tmp_path: Path,
) -> None:
    summary_path = tmp_path / "summary.json"
    smoke_log = tmp_path / "smoke.log"
    smoke_log.write_text("[FAIL] partial\n", encoding="utf-8")
    summary = _summary(summary_path, status="FAIL")
    del summary["checks"]["visual_target_navigation"]  # type: ignore[index]

    report = build_release_report(
        summary=summary,
        summary_path=summary_path,
        smoke_log=smoke_log,
        smoke_exit_code=1,
        start_git={"commit": "abc", "dirty": False},
        ending_git={"commit": "def", "dirty": True},
    )

    assert report["status"] == "FAIL"
    assert "smoke_exit_code=1" in report["failures"]
    assert "visual_target_navigation=MISSING" in report["failures"]
    assert "git_dirty_at_end" in report["failures"]
    assert "git_commit_changed" in report["failures"]


def test_release_script_persists_log_summary_gate_and_latest() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    assert "git status --porcelain" in source
    assert 'smoke_lab_discovery_hri.sh" 2>&1 | tee "${smoke_log}"' in source
    assert "export_lab_discovery_evidence.sh" in source
    assert "finalize_lab_discovery_release.py" in source
    assert '--latest "${latest_json}"' in source
    assert 'exit "${gate_rc}"' in source


def test_lab_discovery_cleanup_rejects_orphan_gazebo_server() -> None:
    source = SMOKE_SCRIPT.read_text(encoding="utf-8")

    assert source.count("pgrep -x gzserver") >= 3
    assert "gzserver sigue vivo tras la parada" in source
