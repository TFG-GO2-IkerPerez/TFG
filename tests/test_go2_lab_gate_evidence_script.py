from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts/go2_lab_gate_evidence.sh"
CONTRACT_PATH = REPO_ROOT / "config/lab/go2_real_adapter_contract.json"


def run_gate_script(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHON"] = sys.executable
    env["TFG_GO2_GATE_EVIDENCE_ROOT"] = str(tmp_path / "gate_evidence")
    return subprocess.run(
        [str(SCRIPT_PATH), *args],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )


def evidence_root(tmp_path: Path) -> Path:
    return tmp_path / "gate_evidence"


def init_session(tmp_path: Path, session: str, *, profile: str | None = None) -> None:
    command = ["init", "--session", session, "--operator", "tester"]
    if profile is not None:
        command += ["--profile", profile]
    completed = run_gate_script(tmp_path, *command)
    assert completed.returncode == 0, completed.stderr


def record_pass(tmp_path: Path, session: str, gate_id: str) -> None:
    evidence_path = tmp_path / f"{gate_id}.txt"
    evidence_path.write_text(f"evidence for {gate_id}\n", encoding="utf-8")
    completed = run_gate_script(
        tmp_path,
        "record",
        "--session",
        session,
        "--gate",
        gate_id,
        "--status",
        "PASS",
        "--operator",
        "tester",
        "--witness",
        "reviewer",
        "--evidence",
        str(evidence_path),
        "--note",
        f"validated {gate_id}",
    )
    assert completed.returncode == 0, completed.stderr


def load_contract() -> dict[str, object]:
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def test_go2_gate_evidence_init_defaults_to_safe_profile(tmp_path: Path) -> None:
    init_session(tmp_path, "safe-default")

    session_path = evidence_root(tmp_path) / "safe-default" / "session.json"
    session = json.loads(session_path.read_text(encoding="utf-8"))
    assert session["canonical_target_profile"] == "HARDWARE_SAFE_LAB"
    assert session["profile_is_actuating"] is False
    assert session["profile_required_gates"] == []

    report = run_gate_script(tmp_path, "report", "--session", "safe-default")
    assert report.returncode == 0, report.stderr
    payload = json.loads(report.stdout)
    assert payload["canonical_target_profile"] == "HARDWARE_SAFE_LAB"
    assert payload["all_required_global_gates_passed"] is False
    assert payload["all_required_profile_gates_passed"] is True
    assert payload["all_required_evidence_passed"] is False


def test_go2_gate_evidence_report_requires_explicit_actuating_profile(
    tmp_path: Path,
) -> None:
    init_session(tmp_path, "mapped-session", profile="HARDWARE_MAPPED_LAB")

    report = run_gate_script(tmp_path, "report", "--session", "mapped-session")
    assert report.returncode != 0
    assert "report exige --profile explicito" in report.stderr


def test_go2_gate_evidence_report_rejects_unknown_profile(tmp_path: Path) -> None:
    init_session(tmp_path, "safe-session")

    report = run_gate_script(
        tmp_path,
        "report",
        "--session",
        "safe-session",
        "--profile",
        "HARDWARE_UNKNOWN_LAB",
    )
    assert report.returncode != 0
    assert "invalid choice" in report.stderr


def test_go2_gate_evidence_report_rejects_profile_mismatch(tmp_path: Path) -> None:
    init_session(tmp_path, "arm-session", profile="HARDWARE_ARM_LAB")

    report = run_gate_script(
        tmp_path,
        "report",
        "--session",
        "arm-session",
        "--profile",
        "HARDWARE_MICRO_LAB",
    )
    assert report.returncode != 0
    assert "no coincide con la sesion" in report.stderr


def test_go2_gate_evidence_report_requires_global_and_profile_passes(
    tmp_path: Path,
) -> None:
    contract = load_contract()
    global_gates = contract["global_required_gates"]
    mapped_required = contract["profiles"]["HARDWARE_MAPPED_LAB"][
        "required_runtime_gates"
    ]
    mapped_profile_gates = [
        gate_id for gate_id in mapped_required if gate_id not in set(global_gates)
    ]

    init_session(tmp_path, "mapped-pass", profile="HARDWARE_MAPPED_LAB")
    for gate_id in global_gates + mapped_profile_gates[:-1]:
        record_pass(tmp_path, "mapped-pass", gate_id)

    partial_report = run_gate_script(
        tmp_path,
        "report",
        "--session",
        "mapped-pass",
        "--profile",
        "HARDWARE_MAPPED_LAB",
    )
    assert partial_report.returncode == 0, partial_report.stderr
    partial_payload = json.loads(partial_report.stdout)
    assert partial_payload["canonical_target_profile"] == "HARDWARE_MAPPED_LAB"
    assert partial_payload["all_required_global_gates_passed"] is True
    assert partial_payload["all_required_profile_gates_passed"] is False
    assert partial_payload["all_required_evidence_passed"] is False

    record_pass(tmp_path, "mapped-pass", mapped_profile_gates[-1])
    final_report = run_gate_script(
        tmp_path,
        "report",
        "--session",
        "mapped-pass",
        "--profile",
        "HARDWARE_MAPPED_LAB",
    )
    assert final_report.returncode == 0, final_report.stderr
    final_payload = json.loads(final_report.stdout)
    assert final_payload["profile"]["required_gate_ids"] == mapped_required
    assert final_payload["all_required_global_gates_passed"] is True
    assert final_payload["all_required_profile_gates_passed"] is True
    assert final_payload["all_required_evidence_passed"] is True
