from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts/go2_lab_gate_evidence.sh"
CONTRACT_PATH = REPO_ROOT / "config/lab/go2_real_adapter_contract.json"
SAFE_VOICE_PATH = REPO_ROOT / "scripts/run_go2_lab_safe_voice.sh"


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


def safe_required_gates() -> list[str]:
    contract = load_contract()
    return contract["profiles"]["HARDWARE_SAFE_LAB"]["required_runtime_gates"]


def assert_canonical_integrity(payload: dict[str, object]) -> None:
    integrity = payload["integrity"]
    assert integrity["algorithm"] == "sha256"
    canonical_payload = {
        key: value for key, value in payload.items() if key != "integrity"
    }
    canonical = json.dumps(
        canonical_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    assert integrity["canonical_payload_sha256"] == sha256(canonical).hexdigest()


def create_complete_safe_report(tmp_path: Path, session: str) -> dict[str, object]:
    init_session(tmp_path, session)
    for gate_id in safe_required_gates():
        record_pass(tmp_path, session, gate_id)
    report = run_gate_script(tmp_path, "report", "--session", session)
    assert report.returncode == 0, report.stderr
    return json.loads(report.stdout)


def validate_with_safe_voice_contract(
    report_path: Path,
) -> subprocess.CompletedProcess[str]:
    source = SAFE_VOICE_PATH.read_text(encoding="utf-8")
    start = source.index('  "$python_bin" - "$report_path" ')
    validator_start = source.index("<<'PY'\n", start) + len("<<'PY'\n")
    validator_end = source.index("\nPY\n}\n", validator_start)
    validator = source[validator_start:validator_end]
    return subprocess.run(
        [sys.executable, "-", str(report_path), str(CONTRACT_PATH), "900"],
        input=validator,
        text=True,
        capture_output=True,
        check=False,
    )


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
    assert payload["schema"] == "tfg.go2.gate-report.v2"
    assert payload["status"] == "incomplete"
    assert payload["complete"] is False
    assert payload["canonical_target_profile"] == "HARDWARE_SAFE_LAB"
    assert payload["all_required_global_gates_passed"] is False
    assert payload["all_required_profile_gates_passed"] is True
    assert payload["all_required_evidence_passed"] is False
    assert set(payload["required_results"]) == set(safe_required_gates())
    assert_canonical_integrity(payload)


def test_go2_gate_evidence_report_v2_complete_contract_happy_path(
    tmp_path: Path,
) -> None:
    payload = create_complete_safe_report(tmp_path, "safe-complete")

    expected_commit = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"], text=True
    ).strip()
    assert payload["schema"] == "tfg.go2.gate-report.v2"
    assert payload["status"] == "complete"
    assert payload["complete"] is True
    assert payload["session_id"] == "safe-complete"
    assert payload["operator"] == "tester"
    assert payload["git"]["commit"] == expected_commit
    assert payload["freshness"]["is_fresh"] is True
    assert payload["all_required_evidence_passed"] is True
    assert set(payload["required_results"]) == set(safe_required_gates())
    assert all(
        result["status"] == "PASS" and result["fresh"] is True
        for result in payload["required_results"].values()
    )
    assert all(evidence["exists"] is True for evidence in payload["evidences"].values())
    for gate_id in safe_required_gates():
        expected_sha256 = sha256((tmp_path / f"{gate_id}.txt").read_bytes()).hexdigest()
        result = payload["required_results"][gate_id]
        evidence = payload["evidences"][gate_id]
        assert result["evidence_sha256"] == expected_sha256
        assert result["evidence_digest"]["kind"] == "file"
        assert result["evidence_digest"]["sha256"] == expected_sha256
        assert evidence["sha256"] == expected_sha256
        assert evidence["digest"] == result["evidence_digest"]
    assert_canonical_integrity(payload)
    validation = validate_with_safe_voice_contract(
        evidence_root(tmp_path) / "safe-complete" / "report_latest.json"
    )
    assert validation.returncode == 0, validation.stderr
    content_validation = run_gate_script(
        tmp_path,
        "validate",
        "--report",
        str(evidence_root(tmp_path) / "safe-complete" / "report_latest.json"),
    )
    assert content_validation.returncode == 0, content_validation.stderr


def test_go2_gate_evidence_rejects_file_substitution_after_record(
    tmp_path: Path,
) -> None:
    create_complete_safe_report(tmp_path, "safe-substitution")
    report_path = evidence_root(tmp_path) / "safe-substitution" / "report_latest.json"
    sealed_report = report_path.read_bytes()
    gate_id = safe_required_gates()[0]
    (tmp_path / f"{gate_id}.txt").write_text("substituted evidence\n", encoding="utf-8")

    regenerated = run_gate_script(tmp_path, "report", "--session", "safe-substitution")
    assert regenerated.returncode != 0
    assert "modificada o sustituida desde record" in regenerated.stderr
    assert report_path.read_bytes() == sealed_report

    validation = run_gate_script(tmp_path, "validate", "--report", str(report_path))
    assert validation.returncode != 0
    assert "modificada o sustituida desde record" in validation.stderr


def test_go2_gate_evidence_hashes_rosbag_directory_deterministically(
    tmp_path: Path,
) -> None:
    session = "rosbag-directory"
    gate_id = safe_required_gates()[0]
    init_session(tmp_path, session)
    rosbag = tmp_path / "rosbag2_20260714"
    rosbag.mkdir()
    (rosbag / "metadata.yaml").write_text(
        "rosbag2_bagfile_information:\n", encoding="utf-8"
    )
    data_dir = rosbag / "data"
    data_dir.mkdir()
    (data_dir / "segment_0.db3").write_bytes(b"sqlite rosbag evidence")

    recorded = run_gate_script(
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
        str(rosbag),
    )
    assert recorded.returncode == 0, recorded.stderr
    record = json.loads(
        (evidence_root(tmp_path) / session / "records.jsonl").read_text(
            encoding="utf-8"
        )
    )
    assert record["evidence_digest"]["kind"] == "directory"
    assert record["evidence_digest"]["file_count"] == 2
    assert record["evidence_digest"]["total_bytes"] == sum(
        item.stat().st_size for item in rosbag.rglob("*") if item.is_file()
    )

    report = run_gate_script(tmp_path, "report", "--session", session)
    assert report.returncode == 0, report.stderr
    payload = json.loads(report.stdout)
    assert (
        payload["required_results"][gate_id]["evidence_digest"]
        == record["evidence_digest"]
    )
    report_path = evidence_root(tmp_path) / session / "report_latest.json"
    validation = run_gate_script(tmp_path, "validate", "--report", str(report_path))
    assert validation.returncode == 0, validation.stderr

    (data_dir / "segment_0.db3").write_bytes(b"replaced rosbag evidence")
    validation = run_gate_script(tmp_path, "validate", "--report", str(report_path))
    assert validation.returncode != 0
    assert "modificada o sustituida desde record" in validation.stderr


def test_go2_gate_evidence_rejects_symlink_evidence_path(tmp_path: Path) -> None:
    session = "unsafe-symlink"
    gate_id = safe_required_gates()[0]
    init_session(tmp_path, session)
    target = tmp_path / "real-evidence.txt"
    target.write_text("evidence\n", encoding="utf-8")
    symlink = tmp_path / "evidence-link.txt"
    symlink.symlink_to(target)

    recorded = run_gate_script(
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
        str(symlink),
    )
    assert recorded.returncode != 0
    assert "no se admiten enlaces simbolicos" in recorded.stderr


def test_go2_gate_evidence_report_detects_tampered_sealed_payload(
    tmp_path: Path,
) -> None:
    payload = create_complete_safe_report(tmp_path, "safe-tamper")
    assert_canonical_integrity(payload)

    payload["operator"] = "tampered"
    report_path = evidence_root(tmp_path) / "safe-tamper" / "report_latest.json"
    report_path.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")
    canonical_payload = {
        key: value for key, value in payload.items() if key != "integrity"
    }
    canonical = json.dumps(
        canonical_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")

    assert (
        payload["integrity"]["canonical_payload_sha256"]
        != sha256(canonical).hexdigest()
    )
    validation = validate_with_safe_voice_contract(report_path)
    assert validation.returncode != 0
    assert "integrity.canonical_payload_sha256 no coincide" in validation.stderr


def test_go2_gate_evidence_report_closes_on_stale_required_evidence(
    tmp_path: Path,
) -> None:
    create_complete_safe_report(tmp_path, "safe-stale")
    records_path = evidence_root(tmp_path) / "safe-stale" / "records.jsonl"
    records = [
        json.loads(line)
        for line in records_path.read_text(encoding="utf-8").splitlines()
    ]
    records[0]["recorded_at"] = (
        (datetime.now(timezone.utc) - timedelta(seconds=901))
        .isoformat()
        .replace("+00:00", "Z")
    )
    records_path.write_text(
        "".join(json.dumps(record, ensure_ascii=True) + "\n" for record in records),
        encoding="utf-8",
    )

    report = run_gate_script(tmp_path, "report", "--session", "safe-stale")
    assert report.returncode == 0, report.stderr
    payload = json.loads(report.stdout)
    stale_gate = safe_required_gates()[0]
    assert payload["status"] == "incomplete"
    assert payload["complete"] is False
    assert payload["all_required_evidence_passed"] is False
    assert payload["freshness"]["is_fresh"] is False
    assert payload["required_results"][stale_gate]["fresh"] is False
    assert_canonical_integrity(payload)


def test_go2_gate_evidence_report_fails_closed_for_invalid_record_data(
    tmp_path: Path,
) -> None:
    init_session(tmp_path, "safe-invalid")
    records_path = evidence_root(tmp_path) / "safe-invalid" / "records.jsonl"
    records_path.write_text("{not-json}\n", encoding="utf-8")

    report = run_gate_script(tmp_path, "report", "--session", "safe-invalid")

    assert report.returncode != 0
    assert "records.jsonl invalido" in report.stderr
    assert not (
        evidence_root(tmp_path) / "safe-invalid" / "report_latest.json"
    ).exists()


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
    assert partial_payload["complete"] is False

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
    assert final_payload["schema"] == "tfg.go2.gate-report.v2"
    assert final_payload["complete"] is True
    assert_canonical_integrity(final_payload)


def test_actuating_report_binds_current_commit_and_tracked_worktree(
    tmp_path: Path,
) -> None:
    profile = "HARDWARE_MICRO_LAB"
    required_gates = load_contract()["profiles"][profile]["required_runtime_gates"]
    init_session(tmp_path, "micro-bound", profile=profile)
    for gate_id in required_gates:
        record_pass(tmp_path, "micro-bound", gate_id)

    report = run_gate_script(
        tmp_path,
        "report",
        "--session",
        "micro-bound",
        "--profile",
        profile,
    )
    assert report.returncode == 0, report.stderr
    payload = json.loads(report.stdout)
    binding = payload["tracked_worktree"]
    expected_commit = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"], text=True
    ).strip()

    assert payload["profile"]["actuating"] is True
    assert binding["format"] == "tfg.go2.tracked-worktree.v1"
    assert binding["algorithm"] == "sha256"
    assert binding["commit"] == expected_commit == payload["git"]["commit"]
    assert len(binding["sha256"]) == 64
    assert binding["tracked_file_count"] > 0
    assert_canonical_integrity(payload)

    report_path = evidence_root(tmp_path) / "micro-bound" / "report_latest.json"
    validation = run_gate_script(tmp_path, "validate", "--report", str(report_path))
    assert validation.returncode == 0, validation.stderr


def test_actuating_report_validation_rejects_stale_commit_or_worktree_binding(
    tmp_path: Path,
) -> None:
    profile = "HARDWARE_MICRO_LAB"
    required_gates = load_contract()["profiles"][profile]["required_runtime_gates"]
    init_session(tmp_path, "micro-stale", profile=profile)
    for gate_id in required_gates:
        record_pass(tmp_path, "micro-stale", gate_id)
    report = run_gate_script(
        tmp_path,
        "report",
        "--session",
        "micro-stale",
        "--profile",
        profile,
    )
    assert report.returncode == 0, report.stderr
    payload = json.loads(report.stdout)
    report_path = evidence_root(tmp_path) / "micro-stale" / "report_latest.json"

    payload["git"]["commit"] = "0" * 40
    payload["tracked_worktree"]["commit"] = "0" * 40
    payload["integrity"]["canonical_payload_sha256"] = sha256(
        json.dumps(
            {key: value for key, value in payload.items() if key != "integrity"},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")
    ).hexdigest()
    report_path.write_text(json.dumps(payload, ensure_ascii=True), encoding="utf-8")

    validation = run_gate_script(tmp_path, "validate", "--report", str(report_path))
    assert validation.returncode != 0
    assert "no corresponde al commit actual" in validation.stderr
