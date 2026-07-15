from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Callable

import pytest


ROOT = Path(__file__).resolve().parents[1]
REPORT_SCRIPT = ROOT / "scripts" / "go2_lab_readiness_report.sh"
SMOKE_SCRIPT = ROOT / "scripts" / "smoke_go2_lab_readiness_report.sh"
OFFLINE_RELEASE_REQUIRED_CHECKS = [
    "json_contracts",
    "git_diff_check",
    "pytest_fast_offline",
    "asr_readiness",
    "semantic_interpreter_contract",
    "hri_command_ledger_contract",
    "go2_bridge_contract",
    "semantic_local_model",
    "semantic_gemini_config",
    "gpu_watchdog",
    "perception_inventory_endpoint",
    "perception_inventory_audit",
    "hri_baseline",
    "tts_gateway",
]


def _run(
    *command: str, cwd: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


@pytest.fixture
def readiness_repo(tmp_path: Path) -> dict[str, Any]:
    repo = tmp_path / "repo"
    scripts = repo / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy2(REPORT_SCRIPT, scripts / REPORT_SCRIPT.name)

    for name in (
        "validate_go2_real_adapter_contract.sh",
        "validate_go2_physical_stop_protocol.sh",
    ):
        path = scripts / name
        path.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        path.chmod(0o755)

    gate_script = scripts / "go2_lab_gate_evidence.sh"
    gate_script.write_text(
        '#!/usr/bin/env bash\nset -euo pipefail\ncat "$TFG_TEST_GATE_REPORT"\n',
        encoding="utf-8",
    )
    gate_script.chmod(0o755)

    _write_json(
        repo / "config" / "lab" / "go2_real_adapter_contract.json",
        {
            "version": "test-contract-v1",
            "default_policy": {"publish_control": False},
            "observed_read_only_topics": ["/state"],
            "control_candidates_for_bridge": ["/arm_Command"],
        },
    )
    _write_json(
        repo / "config" / "lab" / "go2_physical_stop_protocol.json",
        {"version": "test-stop-v1", "status": "GATED", "stop_layers": ["physical"]},
    )

    assert _run("git", "init", "-q", cwd=repo).returncode == 0
    assert (
        _run(
            "git", "config", "user.email", "tests@example.invalid", cwd=repo
        ).returncode
        == 0
    )
    assert (
        _run("git", "config", "user.name", "Readiness Tests", cwd=repo).returncode == 0
    )
    assert _run("git", "add", ".", cwd=repo).returncode == 0
    assert _run("git", "commit", "-qm", "fixture", cwd=repo).returncode == 0
    commit = _run("git", "rev-parse", "HEAD", cwd=repo).stdout.strip()

    from datetime import datetime, timezone

    now = (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )
    static_dir = tmp_path / "static"
    static_required = [
        "contract_manifest",
        "cyclonedds",
        "ros_network_scope",
        "interface_present",
        "ros_graph_readonly",
        "no_motion_policy",
    ]
    static = {
        "schema": "tfg.go2-static-readiness.v2",
        "status": "PASS",
        "complete": True,
        "recorded_at": now,
        "scope": "go2_read_only_static_readiness_no_motion",
        "git": {"branch": "fixture", "commit": commit},
        "freshness": {"age_seconds": 0, "max_age_seconds": 300, "is_fresh": True},
        "required_checks": static_required,
        "required_results": [
            {"name": name, "status": "PASS"} for name in static_required
        ],
        "integrity": {
            "required_order_valid": True,
            "missing_checks": [],
            "duplicate_checks": [],
            "unexpected_checks": [],
            "non_pass_checks": [],
            "git_commit_present": True,
            "timestamps_fresh": True,
        },
        "activation_effect": "none",
    }
    static_path = static_dir / "summary.json"
    _write_json(static_path, static)
    (static_dir / "summary.txt").write_text(
        "status=PASS\ninterface=lo\n", encoding="utf-8"
    )

    offline = {
        "schema": "tfg.hri-offline-release.v2",
        "version": "2026.07.hri-offline-release-v2",
        "status": "PASS",
        "complete": True,
        "recorded_at": now,
        "scope": "offline_hri_no_robot_no_ros_gui",
        "git": {"branch": "fixture", "commit": commit},
        "freshness": {"age_seconds": 0, "max_age_seconds": 300, "is_fresh": True},
        "required_checks": OFFLINE_RELEASE_REQUIRED_CHECKS,
        "required_results": [
            {"name": name, "status": "PASS"} for name in OFFLINE_RELEASE_REQUIRED_CHECKS
        ],
        "checks": [
            {"name": name, "status": "PASS"} for name in OFFLINE_RELEASE_REQUIRED_CHECKS
        ],
        "integrity": {
            "required_order_valid": True,
            "missing_checks": [],
            "duplicate_checks": [],
            "unexpected_checks": [],
            "non_pass_checks": [],
            "git_commit_present": True,
            "timestamps_fresh": True,
        },
    }
    offline_path = tmp_path / "offline" / "latest.json"
    _write_json(offline_path, offline)

    gate = {
        "schema": "tfg.go2.gate-report.v2",
        "status": "complete",
        "complete": True,
        "generated_at": now,
        "session_id": "lab-session",
        "operator": "operator",
        "session": {"operator": "operator", "note": "supervised evidence"},
        "profile": {"required_gate_ids": ["supervisor_present"]},
        "required_results": {
            "supervisor_present": {
                "status": "PASS",
                "evidence_exists": True,
                "fresh": True,
                "age_seconds": 0,
            }
        },
        "all_required_evidence_passed": True,
        "control_publish_remains_disabled": True,
        "activation_effect": "none",
        "git": {"branch": "fixture", "commit": commit},
        "freshness": {"age_seconds": 0, "max_age_seconds": 900, "is_fresh": True},
    }
    gate_path = tmp_path / "gates" / "report.json"
    _write_json(gate_path, gate)

    output_root = tmp_path / "reports"
    env = os.environ.copy()
    env.update(
        {
            "PYTHON": sys.executable,
            "TFG_TEST_GATE_REPORT": str(gate_path),
            "TFG_GO2_STATIC_READINESS_LATEST": str(static_path),
            "TFG_HRI_OFFLINE_RELEASE_LATEST": str(offline_path),
            "TFG_GO2_READINESS_OUTPUT_ROOT": str(output_root),
        }
    )

    def execute() -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
        completed = _run(
            "bash",
            str(scripts / REPORT_SCRIPT.name),
            "--session",
            "lab-session",
            "--interface",
            "lo",
            cwd=repo,
            env=env,
        )
        return completed, json.loads(completed.stdout)

    return {
        "repo": repo,
        "commit": commit,
        "static": static,
        "static_path": static_path,
        "offline": offline,
        "offline_path": offline_path,
        "gate": gate,
        "gate_path": gate_path,
        "output_root": output_root,
        "execute": execute,
    }


def test_ready_requires_current_fresh_complete_evidence(
    readiness_repo: dict[str, Any]
) -> None:
    completed, report = readiness_repo["execute"]()

    assert completed.returncode == 0, completed.stderr
    assert report["status"] == "READY_FOR_READ_ONLY_LAB_SESSION"
    assert report["reason"] == "all_required_evidence_valid"
    assert report["ready_for_read_only_lab_session"] is True
    assert report["blocking_reasons"] == []
    assert report["warning_reasons"] == []
    assert report["physical_motion_allowed"] is False
    assert all(check["status"] == "PASS" for check in report["evidence_checks"])
    assert not (
        readiness_repo["repo"] / "var" / "go2_lab_safe" / "readiness_report_latest.txt"
    ).exists()
    assert (readiness_repo["output_root"] / "readiness_report_latest.txt").is_file()


@pytest.mark.parametrize(
    ("artifact", "mutate", "expected_status", "expected_reason"),
    [
        (
            "static",
            lambda payload: payload.update(
                status="WARN",
                complete=False,
                required_results=[
                    {
                        **item,
                        "status": (
                            "WARN"
                            if item["name"] == "ros_graph_readonly"
                            else item["status"]
                        ),
                    }
                    for item in payload["required_results"]
                ],
            ),
            "WARN",
            "snapshot_status_warn",
        ),
        (
            "static",
            lambda payload: payload.update(recorded_at="2000-01-01T00:00:00Z"),
            "WARN",
            "snapshot_stale",
        ),
        (
            "offline",
            lambda payload: payload["git"].update(commit="1" * 40),
            "BLOCKED",
            "snapshot_commit_differs_from_current_head",
        ),
        (
            "gate",
            lambda payload: payload.update(session_id="readiness-smoke"),
            "BLOCKED",
            "smoke_gate_report_not_operational_evidence",
        ),
    ],
)
def test_warn_snapshots_never_declare_ready(
    readiness_repo: dict[str, Any],
    artifact: str,
    mutate: Callable[[dict[str, Any]], None],
    expected_status: str,
    expected_reason: str,
) -> None:
    payload = readiness_repo[artifact]
    mutate(payload)
    _write_json(readiness_repo[f"{artifact}_path"], payload)

    completed, report = readiness_repo["execute"]()

    assert completed.returncode == 1
    assert report["status"] == expected_status
    assert report["ready_for_read_only_lab_session"] is False
    reason_codes = {item["code"] for item in report["reasons"]}
    if expected_reason == "snapshot_status_warn":
        assert "static_required_evidence" in reason_codes
    elif expected_reason == "snapshot_stale":
        assert "static_freshness" in reason_codes
    elif expected_reason == "snapshot_commit_differs_from_current_head":
        assert "offline_release_commit" in reason_codes
    else:
        assert "gate_provenance" in reason_codes


def test_missing_required_gate_evidence_is_blocked(
    readiness_repo: dict[str, Any]
) -> None:
    gate = readiness_repo["gate"]
    gate["status"] = "incomplete"
    gate["complete"] = False
    gate["all_required_evidence_passed"] = False
    gate["required_results"]["supervisor_present"].update(
        status="PENDING", evidence_exists=False, fresh=False
    )
    _write_json(readiness_repo["gate_path"], gate)

    completed, report = readiness_repo["execute"]()

    assert completed.returncode == 1
    assert report["status"] == "BLOCKED"
    assert any(item["code"] == "gate_required_evidence" for item in report["reasons"])


def test_interface_mismatch_is_blocked(readiness_repo: dict[str, Any]) -> None:
    readiness_repo["static_path"].with_name("summary.txt").write_text(
        "status=PASS\ninterface=eth-other\n", encoding="utf-8"
    )

    completed, report = readiness_repo["execute"]()

    assert completed.returncode == 1
    assert report["status"] == "BLOCKED"
    assert report["interface_checks"]["matches"] is False
    assert any(item["code"] == "interface" for item in report["reasons"])


def test_smoke_report_does_not_touch_operational_latest() -> None:
    completed = _run(
        "bash",
        str(SMOKE_SCRIPT),
        cwd=ROOT,
        env={**os.environ, "PYTHON": sys.executable},
    )

    assert completed.returncode == 0, completed.stderr
    assert "smoke bloqueada" in completed.stdout
