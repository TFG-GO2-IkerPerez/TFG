from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = REPO_ROOT / "config/lab/go2_gate_evidence.schema.json"
LAB_DAY_PATH = REPO_ROOT / "scripts/go2_lab_day.sh"
STATIC_READINESS_PATH = REPO_ROOT / "scripts/go2_lab_static_readiness.sh"


def test_go2_gate_evidence_schema_keeps_activation_effect_none() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["properties"]["version"]["const"] == "2026.05.go2-gate-evidence-v1"
    assert schema["properties"]["activation_effect"]["const"] == "none"
    assert {"gate_id", "status", "operator", "activation_effect"} <= set(
        schema["required"]
    )


def test_actuating_gate_reports_bind_the_current_tracked_worktree() -> None:
    source = (REPO_ROOT / "scripts/go2_lab_gate_evidence.sh").read_text(
        encoding="utf-8"
    )

    assert 'TRACKED_WORKTREE_DIGEST_FORMAT = "tfg.go2.tracked-worktree.v1"' in source
    assert "def tracked_worktree_digest" in source
    assert '"git", "-C", str(repo_root), "ls-files", "-z"' in source
    assert "def validate_actuating_source_binding" in source
    assert "informe actuante no corresponde al commit actual" in source
    assert "informe actuante no corresponde al worktree rastreado actual" in source


def test_go2_lab_day_exposes_supervised_gate_workflow() -> None:
    source = LAB_DAY_PATH.read_text(encoding="utf-8")
    assert "gates-init" in source
    assert "gates-report" in source
    assert "go2_lab_gate_evidence.sh" in source


def test_static_readiness_publishes_fresh_v2_read_only_evidence() -> None:
    source = STATIC_READINESS_PATH.read_text(encoding="utf-8")

    assert '"schema": "tfg.go2-static-readiness.v2"' in source
    assert '"complete": integrity_ok' in source
    assert '"required_results": required_results' in source
    assert '"git_commit_present": git_commit_present' in source
    assert '"timestamps_fresh": timestamps_fresh' in source
    assert '"activation_effect": "none"' in source
    assert "TFG_GO2_REAL_MOTION_ENABLE=1" in source
    assert "ros2 topic pub /cmd_vel" in source


def test_prepare_runs_the_focal_ros_offline_release_gate() -> None:
    source = LAB_DAY_PATH.read_text(encoding="utf-8")

    assert "run_ros_offline_workspace_bridge_gate" in source
    assert "--ros-offline-only" in source
    assert "ros_offline_release" in source
    prepare_block = source.split("  prepare)\n", 1)[1].split("    ;;", 1)[0]
    assert prepare_block.index("run_offline_release") < prepare_block.index(
        "run_ros_offline_workspace_bridge_gate"
    )
    assert prepare_block.index(
        "run_ros_offline_workspace_bridge_gate"
    ) < prepare_block.index("run_rehearsal")


def _run_lab_day_gate(
    tmp_path: Path, session: str, command: str, *args: str
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update(
        {
            "TFG_GO2_GATE_EVIDENCE_ROOT": str(tmp_path / "evidence"),
            "TFG_GO2_GATE_SESSION": session,
            "TFG_GO2_GATE_OPERATOR": "contract-test",
            "TFG_ROS_LAB_ENV": str(tmp_path / "missing.env"),
        }
    )
    return subprocess.run(
        [str(LAB_DAY_PATH), command, *args],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )


def test_go2_lab_day_gate_profile_defaults_to_safe(tmp_path: Path) -> None:
    result = _run_lab_day_gate(tmp_path, "safe-default", "gates-init")

    assert result.returncode == 0, result.stderr
    session = json.loads(
        (tmp_path / "evidence/safe-default/session.json").read_text(encoding="utf-8")
    )
    assert session["canonical_target_profile"] == "HARDWARE_SAFE_LAB"


def test_go2_lab_day_forwards_explicit_profile_to_init_and_report(
    tmp_path: Path,
) -> None:
    profile = "HARDWARE_MICRO_LAB"
    init = _run_lab_day_gate(
        tmp_path, "micro-explicit", "gates-init", "--profile", profile
    )
    report = _run_lab_day_gate(
        tmp_path, "micro-explicit", "gates-report", "--profile", profile
    )

    assert init.returncode == 0, init.stderr
    assert report.returncode == 0, report.stderr
    payload = json.loads(
        (tmp_path / "evidence/report_latest.json").read_text(encoding="utf-8")
    )
    assert payload["canonical_target_profile"] == profile
