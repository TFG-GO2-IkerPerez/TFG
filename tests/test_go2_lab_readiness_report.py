from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
REPORT_SCRIPT = REPO_ROOT / "scripts/go2_lab_readiness_report.sh"
GATE_SCRIPT = REPO_ROOT / "scripts/go2_lab_gate_evidence.sh"
SMOKE_SCRIPT = REPO_ROOT / "scripts/smoke_go2_lab_readiness_report.sh"
CONTRACT_PATH = REPO_ROOT / "config/lab/go2_real_adapter_contract.json"
STATIC_REQUIRED_CHECKS = [
    "contract_manifest",
    "cyclonedds",
    "ros_network_scope",
    "interface_present",
    "ros_graph_readonly",
    "no_motion_policy",
]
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
    command: list[str], *, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=20,
    )


def _recorded_at(*, stale: bool = False) -> str:
    value = datetime.now(timezone.utc)
    if stale:
        value -= timedelta(minutes=10)
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload) + "\n", encoding="utf-8")


def _complete_gate_evidence(tmp_path: Path, env: dict[str, str], session: str) -> None:
    initialized = _run(
        [
            str(GATE_SCRIPT),
            "init",
            "--session",
            session,
            "--operator",
            "contract-test",
        ],
        env=env,
    )
    assert initialized.returncode == 0, initialized.stderr

    contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    required_gates = contract["profiles"]["HARDWARE_SAFE_LAB"]["required_runtime_gates"]
    for gate_id in required_gates:
        evidence = tmp_path / f"{gate_id}.txt"
        evidence.write_text(f"contract evidence for {gate_id}\n", encoding="utf-8")
        recorded = _run(
            [
                str(GATE_SCRIPT),
                "record",
                "--session",
                session,
                "--gate",
                gate_id,
                "--status",
                "PASS",
                "--operator",
                "contract-test",
                "--witness",
                "contract-reviewer",
                "--evidence",
                str(evidence),
                "--note",
                "isolated contractual fixture",
            ],
            env=env,
        )
        assert recorded.returncode == 0, recorded.stderr


def _prepare_evidence(
    tmp_path: Path,
    *,
    static_status: str = "PASS",
    static_stale: bool = False,
    static_commit: str | None = None,
    include_release: bool = True,
) -> tuple[dict[str, str], str]:
    current_commit = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"], text=True
    ).strip()
    current_branch = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "branch", "--show-current"], text=True
    ).strip()
    env = os.environ.copy()
    env.update(
        {
            "PYTHON": sys.executable,
            "TFG_GO2_GATE_EVIDENCE_ROOT": str(tmp_path / "gates"),
            "TFG_GO2_READINESS_OUTPUT_ROOT": str(tmp_path / "output"),
            "TFG_GO2_STATIC_READINESS_LATEST": str(tmp_path / "static/summary.json"),
            "TFG_HRI_OFFLINE_RELEASE_LATEST": str(tmp_path / "release.json"),
            "TFG_GO2_INTERFACE": "lo",
            "TFG_GO2_READINESS_MAX_AGE_SECONDS": "300",
        }
    )
    env.pop("TFG_GO2_READINESS_SMOKE", None)

    session = "readiness-contract"
    _complete_gate_evidence(tmp_path, env, session)
    static_complete = static_status == "PASS"
    static_payload: dict[str, object] = {
        "schema": "tfg.go2-static-readiness.v2",
        "status": static_status,
        "complete": static_complete,
        "scope": "go2_read_only_static_readiness_no_motion",
        "interface": "lo",
        "recorded_at": _recorded_at(stale=static_stale),
        "git": {
            "branch": current_branch,
            "commit": static_commit or current_commit,
        },
        "freshness": {
            "age_seconds": 0,
            "max_age_seconds": 300,
            "is_fresh": True,
        },
        "required_checks": STATIC_REQUIRED_CHECKS,
        "required_results": [
            {"name": name, "status": "PASS"} for name in STATIC_REQUIRED_CHECKS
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
    _write_json(Path(env["TFG_GO2_STATIC_READINESS_LATEST"]), static_payload)

    if include_release:
        release_checks = OFFLINE_RELEASE_REQUIRED_CHECKS
        release_payload: dict[str, object] = {
            "schema": "tfg.hri-offline-release.v2",
            "version": "2026.07.hri-offline-release-v2",
            "status": "PASS",
            "complete": True,
            "scope": "offline_hri_no_robot_no_ros_gui",
            "recorded_at": _recorded_at(),
            "git": {"branch": current_branch, "commit": current_commit},
            "freshness": {
                "age_seconds": 0,
                "max_age_seconds": 300,
                "is_fresh": True,
            },
            "required_checks": release_checks,
            "required_results": [
                {"name": name, "status": "PASS"} for name in release_checks
            ],
            "checks": [{"name": name, "status": "PASS"} for name in release_checks],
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
        _write_json(Path(env["TFG_HRI_OFFLINE_RELEASE_LATEST"]), release_payload)
    return env, session


def _run_report(
    env: dict[str, str], session: str
) -> tuple[subprocess.CompletedProcess[str], dict[str, object]]:
    result = _run(
        [str(REPORT_SCRIPT), "--session", session, "--interface", "lo"], env=env
    )
    return result, json.loads(result.stdout)


def test_go2_lab_readiness_report_requires_all_current_evidence(
    tmp_path: Path,
) -> None:
    operational_latest = REPO_ROOT / "var/go2_lab_safe/readiness_report_latest.txt"
    before = operational_latest.read_bytes() if operational_latest.exists() else None
    env, session = _prepare_evidence(tmp_path)

    result, report = _run_report(env, session)

    assert result.returncode == 0, result.stderr
    assert report["status"] == "READY_FOR_READ_ONLY_LAB_SESSION"
    assert report["reason"] == "all_required_evidence_valid"
    assert report["reasons"] == []
    assert report["physical_motion_allowed"] is False
    assert report["interface_checks"]["status"] == "PASS"
    current_commit = report["commit_checks"]["current"]["commit"]
    assert report["commit_checks"]["gate_evidence_commit"] == current_commit
    assert report["commit_checks"]["static_readiness_commit"] == current_commit
    assert report["commit_checks"]["offline_release_commit"] == current_commit
    latest = Path(env["TFG_GO2_READINESS_OUTPUT_ROOT"]) / "readiness_report_latest.txt"
    assert latest.is_file()
    assert (
        operational_latest.read_bytes() if operational_latest.exists() else None
    ) == before


@pytest.mark.parametrize(
    ("evidence_options", "expected_status", "expected_reason"),
    [
        ({"static_status": "WARN"}, "WARN", "static_required_evidence"),
        ({"static_stale": True}, "WARN", "static_freshness"),
        ({"static_commit": "0" * 40}, "BLOCKED", "static_commit"),
        ({"include_release": False}, "BLOCKED", "offline_release"),
    ],
)
def test_go2_lab_readiness_report_fails_closed_for_invalid_evidence(
    tmp_path: Path,
    evidence_options: dict[str, object],
    expected_status: str,
    expected_reason: str,
) -> None:
    env, session = _prepare_evidence(tmp_path, **evidence_options)

    result, report = _run_report(env, session)

    assert result.returncode != 0
    assert report["status"] == expected_status
    assert any(item["code"] == expected_reason for item in report["reasons"])
    assert report["physical_motion_allowed"] is False


def test_go2_lab_readiness_report_smoke_is_isolated_and_blocked() -> None:
    result = _run([str(SMOKE_SCRIPT)], env=os.environ.copy())

    assert result.returncode == 0, result.stderr
    assert "evidencia smoke bloqueada" in result.stdout
