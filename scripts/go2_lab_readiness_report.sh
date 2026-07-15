#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

exec "$python_bin" - "$repo_root" "$@" <<'PY'
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


GIT_COMMIT_PATTERN = re.compile(r"[0-9a-f]{40}")
STATIC_SCHEMA = "tfg.go2-static-readiness.v2"
STATIC_SCOPE = "go2_read_only_static_readiness_no_motion"
STATIC_REQUIRED_CHECKS = [
    "contract_manifest",
    "cyclonedds",
    "ros_network_scope",
    "interface_present",
    "ros_graph_readonly",
    "no_motion_policy",
]
GATE_SCHEMA = "tfg.go2.gate-report.v2"
OFFLINE_RELEASE_SCHEMA = "tfg.hri-offline-release.v2"
OFFLINE_RELEASE_SCOPE = "offline_hri_no_robot_no_ros_gui"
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
DEFAULT_MAX_AGE_SECONDS = 300


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def now_stamp() -> str:
    return utc_now().strftime("%Y%m%d-%H%M%S-%f")


def now_iso() -> str:
    return utc_now().isoformat()


def parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def age_seconds(value: object) -> int | None:
    parsed = parse_datetime(value)
    if parsed is None:
        return None
    age = int((utc_now() - parsed).total_seconds())
    if age < -60:
        return None
    return max(0, age)


def run_check(root: Path, name: str, command: list[str]) -> dict[str, Any]:
    completed = subprocess.run(
        command,
        cwd=root,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    return {
        "name": name,
        "command": command,
        "status": "PASS" if completed.returncode == 0 else "FAIL",
        "returncode": completed.returncode,
        "output": completed.stdout.strip().splitlines()[-20:],
    }


def git_output(root: Path, *arguments: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(root), *arguments],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return completed.stdout.strip() if completed.returncode == 0 else ""


def load_json_if_exists(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    if not path.is_file():
        return None, f"missing JSON evidence: {path}"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return None, f"unreadable JSON evidence {path}: {exc}"
    if not isinstance(payload, dict):
        return None, f"JSON evidence is not an object: {path}"
    return payload, None


def read_text_pointer(path: Path) -> str | None:
    if not path.is_file():
        return None
    value = path.read_text(encoding="utf-8").strip()
    return value or None


def read_key_value(path: Path, key: str) -> str | None:
    if not path.is_file():
        return None
    prefix = f"{key}="
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(prefix):
            return line.removeprefix(prefix).strip() or None
    return None


def required_results_valid(
    payload: dict[str, Any], *, expected_names: list[str] | None = None
) -> tuple[bool, list[str]]:
    required = payload.get("required_checks")
    if required is None and isinstance(payload.get("profile"), dict):
        required = payload["profile"].get("required_gate_ids")
    results = payload.get("required_results")
    if not isinstance(required, list) or not required:
        return False, ["required_checks"]
    if expected_names is not None and required != expected_names:
        return False, ["required_checks_contract"]

    normalized: list[dict[str, Any]]
    if isinstance(results, dict):
        normalized = [
            {"name": name, **value}
            for name, value in results.items()
            if isinstance(name, str) and isinstance(value, dict)
        ]
    elif isinstance(results, list):
        normalized = [item for item in results if isinstance(item, dict)]
    else:
        return False, ["required_results"]

    names = [item.get("name") for item in normalized]
    problems: list[str] = []
    if names != required:
        problems.append("required_results_order_or_membership")
    if any(item.get("status") != "PASS" for item in normalized):
        problems.append("required_result_not_pass")
    return not problems, problems


def integrity_valid(payload: dict[str, Any]) -> bool:
    integrity = payload.get("integrity")
    return bool(
        isinstance(integrity, dict)
        and integrity.get("required_order_valid") is True
        and integrity.get("git_commit_present") is True
        and integrity.get("missing_checks") == []
        and integrity.get("duplicate_checks") == []
        and integrity.get("unexpected_checks") == []
        and integrity.get("non_pass_checks") == []
    )


def smoke_marked(payload: dict[str, Any], source: Path | None = None) -> bool:
    values: list[object] = [
        payload.get("session_id"),
        payload.get("operator"),
        payload.get("provenance"),
        str(source) if source is not None else None,
    ]
    session = payload.get("session")
    if isinstance(session, dict):
        values.extend([session.get("session_id"), session.get("operator"), session.get("note")])
    checks = payload.get("checks")
    if isinstance(checks, list):
        values.extend(item.get("name") for item in checks if isinstance(item, dict))
    return any(isinstance(value, str) and "smoke" in value.casefold() for value in values)


root = Path(sys.argv[1]).resolve()
parser = argparse.ArgumentParser(
    description="Genera informe integrado Go2 sin publicar comandos ni habilitar movimiento."
)
parser.add_argument("--session", default="")
parser.add_argument("--interface", default=os.getenv("TFG_GO2_INTERFACE", "").strip())
args = parser.parse_args(sys.argv[2:])

assessment_checks: list[dict[str, Any]] = []


def assess(name: str, status: str, reason: str, **details: Any) -> None:
    assessment_checks.append(
        {"name": name, "status": status, "reason": reason, **details}
    )


try:
    maximum_age_seconds = int(
        os.getenv("TFG_GO2_READINESS_MAX_AGE_SECONDS", str(DEFAULT_MAX_AGE_SECONDS))
    )
except ValueError:
    maximum_age_seconds = DEFAULT_MAX_AGE_SECONDS
    assess(
        "readiness_configuration",
        "BLOCKED",
        "TFG_GO2_READINESS_MAX_AGE_SECONDS is not an integer",
    )
if maximum_age_seconds <= 0:
    maximum_age_seconds = DEFAULT_MAX_AGE_SECONDS
    assess(
        "readiness_configuration",
        "BLOCKED",
        "TFG_GO2_READINESS_MAX_AGE_SECONDS must be positive",
    )

output_root_override = os.getenv("TFG_GO2_READINESS_OUTPUT_ROOT", "").strip()
output_root = (
    Path(output_root_override).expanduser().resolve()
    if output_root_override
    else root / "var" / "go2_lab_safe"
)
output_root.mkdir(parents=True, exist_ok=True)
output_dir = output_root / f"readiness_report_{now_stamp()}"
output_dir.mkdir(parents=True, exist_ok=False)

checks = [
    run_check(
        root,
        "go2_real_adapter_contract",
        [str(root / "scripts" / "validate_go2_real_adapter_contract.sh")],
    ),
    run_check(
        root,
        "go2_physical_stop_protocol",
        [str(root / "scripts" / "validate_go2_physical_stop_protocol.sh")],
    ),
]
all_checks_pass = all(item["status"] == "PASS" for item in checks)
assess(
    "local_contracts",
    "PASS" if all_checks_pass else "BLOCKED",
    "required local contracts pass" if all_checks_pass else "required local contract failed",
)

current_commit = git_output(root, "rev-parse", "HEAD")
current_branch = git_output(root, "branch", "--show-current")
if not GIT_COMMIT_PATTERN.fullmatch(current_commit):
    assess("current_git", "BLOCKED", "current Git commit is unavailable")

gate_report: dict[str, Any] | None = None
gate_report_error: str | None = None
gate_command = [str(root / "scripts" / "go2_lab_gate_evidence.sh"), "report"]
if args.session:
    gate_command += ["--session", args.session]
gate_completed = subprocess.run(
    gate_command,
    cwd=root,
    text=True,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    check=False,
)
if gate_completed.returncode == 0:
    try:
        loaded_gate = json.loads(gate_completed.stdout)
        if isinstance(loaded_gate, dict):
            gate_report = loaded_gate
        else:
            gate_report_error = "gate report JSON is not an object"
    except json.JSONDecodeError as exc:
        gate_report_error = f"invalid gate report JSON: {exc}"
else:
    gate_report_error = (gate_completed.stderr + gate_completed.stdout).strip()

gate_age: int | None = None
gate_commit: str | None = None
gate_all_pass = False
if gate_report is None:
    assess("gate_evidence", "BLOCKED", gate_report_error or "gate evidence is missing")
else:
    gate_commit_value = gate_report.get("git", {}).get("commit")
    gate_commit = gate_commit_value if isinstance(gate_commit_value, str) else None
    required_results = gate_report.get("required_results")
    gate_record_ages = (
        [
            item.get("age_seconds")
            for item in required_results.values()
            if isinstance(item, dict) and isinstance(item.get("age_seconds"), int)
        ]
        if isinstance(required_results, dict)
        else []
    )
    gate_report_age = age_seconds(gate_report.get("generated_at"))
    gate_ages = [age for age in [gate_report_age, *gate_record_ages] if age is not None]
    gate_age = max(gate_ages, default=None)
    gate_all_pass = bool(
        gate_report.get("schema") == GATE_SCHEMA
        and gate_report.get("status") == "complete"
        and gate_report.get("complete") is True
        and gate_report.get("all_required_evidence_passed") is True
        and gate_report.get("control_publish_remains_disabled") is True
        and gate_report.get("activation_effect") == "none"
    )
    gate_results_ok, gate_result_problems = required_results_valid(gate_report)
    gate_bindings_ok = bool(
        isinstance(required_results, dict)
        and required_results
        and all(
            isinstance(result, dict)
            and result.get("evidence_exists") is True
            and result.get("fresh") is True
            for result in required_results.values()
        )
    )
    if not gate_bindings_ok:
        gate_result_problems.append("required_evidence_missing_or_stale")
    gate_results_ok = gate_results_ok and gate_bindings_ok
    gate_all_pass = gate_all_pass and gate_results_ok
    if smoke_marked(gate_report) or os.getenv("TFG_GO2_READINESS_SMOKE", "") == "1":
        assess("gate_provenance", "BLOCKED", "smoke evidence cannot authorize a lab session")
    else:
        assess("gate_provenance", "PASS", "gate evidence is not marked as smoke")
    assess(
        "gate_required_evidence",
        "PASS" if gate_all_pass else "BLOCKED",
        "all required gate evidence passes"
        if gate_all_pass
        else "gate evidence is incomplete or invalid",
        problems=gate_result_problems,
    )
    gate_fresh = bool(
        gate_report.get("freshness", {}).get("is_fresh") is True
        and gate_age is not None
        and gate_age <= maximum_age_seconds
    )
    assess(
        "gate_freshness",
        "PASS" if gate_fresh else "WARN",
        "gate evidence is fresh" if gate_fresh else "gate evidence is stale or undated",
        age_seconds=gate_age,
        max_age_seconds=maximum_age_seconds,
    )
    gate_commit_matches = bool(gate_commit and gate_commit == current_commit)
    assess(
        "gate_commit",
        "PASS" if gate_commit_matches else "BLOCKED",
        "gate evidence matches current commit"
        if gate_commit_matches
        else "gate evidence belongs to another or unknown commit",
        evidence_commit=gate_commit,
        current_commit=current_commit,
    )

static_override = os.getenv("TFG_GO2_STATIC_READINESS_LATEST", "").strip()
static_pointer = read_text_pointer(
    root / "var" / "go2_lab_safe" / "static_readiness_latest.txt"
)
if static_override:
    static_path = Path(static_override).expanduser().resolve()
    if static_path.is_dir():
        static_path = static_path / "summary.json"
    static_dir = static_path.parent
    latest_static_readiness = str(static_path)
elif static_pointer:
    static_dir = Path(static_pointer).expanduser().resolve()
    static_path = static_dir / "summary.json"
    latest_static_readiness = static_pointer
else:
    static_path = root / "var" / "go2_lab_safe" / "static_readiness_latest.json"
    static_dir = static_path.parent
    latest_static_readiness = None
static_report, static_report_error = load_json_if_exists(static_path)

static_age: int | None = None
static_commit: str | None = None
static_interface: str | None = None
if static_report is None:
    assess("static_readiness", "BLOCKED", static_report_error or "static evidence is missing")
else:
    static_age = age_seconds(static_report.get("recorded_at"))
    static_commit_value = static_report.get("git", {}).get("commit")
    static_commit = static_commit_value if isinstance(static_commit_value, str) else None
    static_interface_value = static_report.get("interface")
    static_interface = (
        static_interface_value.strip()
        if isinstance(static_interface_value, str) and static_interface_value.strip()
        else read_key_value(static_dir / "summary.txt", "interface")
    )
    static_contract_ok = bool(
        static_report.get("schema") == STATIC_SCHEMA
        and static_report.get("scope") == STATIC_SCOPE
        and static_report.get("activation_effect") == "none"
        and integrity_valid(static_report)
        and not smoke_marked(static_report, static_path)
    )
    assess(
        "static_contract",
        "PASS" if static_contract_ok else "BLOCKED",
        "static evidence contract is valid"
        if static_contract_ok
        else "static evidence contract is invalid",
    )
    static_results_ok, static_result_problems = required_results_valid(
        static_report, expected_names=STATIC_REQUIRED_CHECKS
    )
    static_status = static_report.get("status")
    static_complete = static_report.get("complete") is True
    if static_status == "PASS" and static_complete and static_results_ok:
        static_state = "PASS"
        static_reason = "static read-only evidence is complete and passes"
    elif static_status == "WARN":
        static_state = "WARN"
        static_reason = "static read-only evidence contains warnings"
    else:
        static_state = "BLOCKED"
        static_reason = "static read-only evidence is incomplete or failed"
    assess(
        "static_required_evidence",
        static_state,
        static_reason,
        problems=static_result_problems,
        evidence_status=static_status,
    )
    static_fresh = bool(
        static_report.get("freshness", {}).get("is_fresh") is True
        and static_report.get("integrity", {}).get("timestamps_fresh") is True
        and static_age is not None
        and static_age <= maximum_age_seconds
    )
    assess(
        "static_freshness",
        "PASS" if static_fresh else "WARN",
        "static evidence is fresh" if static_fresh else "static evidence is stale or undated",
        age_seconds=static_age,
        max_age_seconds=maximum_age_seconds,
    )
    static_commit_matches = bool(static_commit and static_commit == current_commit)
    assess(
        "static_commit",
        "PASS" if static_commit_matches else "BLOCKED",
        "static evidence matches current commit"
        if static_commit_matches
        else "static evidence belongs to another or unknown commit",
        evidence_commit=static_commit,
        current_commit=current_commit,
    )

release_override = os.getenv("TFG_HRI_OFFLINE_RELEASE_LATEST", "").strip()
release_path = (
    Path(release_override).expanduser().resolve()
    if release_override
    else root / "var" / "hri_offline_release" / "latest.json"
)
offline_release, release_error = load_json_if_exists(release_path)
if offline_release is None and not release_override:
    fallback_path = root / "var" / "hri_offline_release" / "latest_summary.json"
    offline_release, release_error = load_json_if_exists(fallback_path)
    if offline_release is not None:
        release_path = fallback_path

release_age: int | None = None
release_commit: str | None = None
if offline_release is None:
    assess("offline_release", "BLOCKED", release_error or "offline release is missing")
else:
    release_age = age_seconds(offline_release.get("recorded_at"))
    release_commit_value = offline_release.get("git", {}).get("commit")
    release_commit = release_commit_value if isinstance(release_commit_value, str) else None
    release_results_ok, release_result_problems = required_results_valid(
        offline_release, expected_names=OFFLINE_RELEASE_REQUIRED_CHECKS
    )
    release_contract_ok = bool(
        offline_release.get("schema") == OFFLINE_RELEASE_SCHEMA
        and offline_release.get("scope") == OFFLINE_RELEASE_SCOPE
        and offline_release.get("status") == "PASS"
        and offline_release.get("complete") is True
        and release_results_ok
        and integrity_valid(offline_release)
        and not smoke_marked(offline_release, release_path)
    )
    assess(
        "offline_release_required_evidence",
        "PASS" if release_contract_ok else "BLOCKED",
        "offline HRI release is complete and passes"
        if release_contract_ok
        else "offline HRI release is incomplete, invalid, or smoke-derived",
        problems=release_result_problems,
    )
    release_fresh = bool(
        offline_release.get("freshness", {}).get("is_fresh") is True
        and offline_release.get("integrity", {}).get("timestamps_fresh") is True
        and release_age is not None
        and release_age <= maximum_age_seconds
    )
    assess(
        "offline_release_freshness",
        "PASS" if release_fresh else "WARN",
        "offline release is fresh" if release_fresh else "offline release is stale or undated",
        age_seconds=release_age,
        max_age_seconds=maximum_age_seconds,
    )
    release_commit_matches = bool(release_commit and release_commit == current_commit)
    assess(
        "offline_release_commit",
        "PASS" if release_commit_matches else "BLOCKED",
        "offline release matches current commit"
        if release_commit_matches
        else "offline release belongs to another or unknown commit",
        evidence_commit=release_commit,
        current_commit=current_commit,
    )

expected_interface = args.interface.strip() or static_interface
interface_path = Path("/sys/class/net") / expected_interface if expected_interface else None
interface_present = bool(interface_path and interface_path.is_dir())
interface_state = None
if interface_present and interface_path is not None:
    try:
        interface_state = (interface_path / "operstate").read_text(encoding="ascii").strip()
    except OSError:
        interface_state = None
interface_matches = bool(
    expected_interface and static_interface and expected_interface == static_interface
)
interface_usable = bool(interface_present and interface_state in {"up", "unknown"})
interface_ok = interface_matches and interface_usable
assess(
    "interface",
    "PASS" if interface_ok else "BLOCKED",
    "interface matches fresh evidence and is available"
    if interface_ok
    else "interface is missing, down, or does not match static evidence",
    expected=expected_interface,
    evidence=static_interface,
    present=interface_present,
    operstate=interface_state,
    matches=interface_matches,
)

blocking_reasons = [item for item in assessment_checks if item["status"] == "BLOCKED"]
warning_reasons = [item for item in assessment_checks if item["status"] == "WARN"]
if blocking_reasons:
    readiness_status = "BLOCKED"
elif warning_reasons:
    readiness_status = "WARN"
else:
    readiness_status = "READY_FOR_READ_ONLY_LAB_SESSION"
reasons = [
    {"code": item["name"], "state": item["status"], "reason": item["reason"]}
    for item in (*blocking_reasons, *warning_reasons)
]

manifest = json.loads(
    (root / "config" / "lab" / "go2_real_adapter_contract.json").read_text(
        encoding="utf-8"
    )
)
stop_protocol = json.loads(
    (root / "config" / "lab" / "go2_physical_stop_protocol.json").read_text(
        encoding="utf-8"
    )
)
control_candidates = manifest["control_candidates_for_bridge"]
latest_voice_session = read_text_pointer(root / "var" / "go2_lab_safe" / "latest_path.txt")
report = {
    "version": "2026.07.go2-lab-readiness-report-v2",
    "generated_at": now_iso(),
    "status": readiness_status,
    "reason": reasons[0]["code"] if reasons else "all_required_evidence_valid",
    "reasons": reasons,
    "blocking_reasons": [item["reason"] for item in reasons if item["state"] == "BLOCKED"],
    "warning_reasons": [item["reason"] for item in reasons if item["state"] == "WARN"],
    "ready_for_read_only_lab_session": readiness_status
    == "READY_FOR_READ_ONLY_LAB_SESSION",
    "physical_motion_allowed": False,
    "physical_motion_status": (
        "BLOCKED_PENDING_VALIDATED_ADAPTER"
        if gate_all_pass
        else "BLOCKED_PENDING_SUPERVISED_GATES"
    ),
    "activation_effect": "none",
    "checks": checks,
    "evidence_checks": assessment_checks,
    "age_checks": {
        "max_age_seconds": maximum_age_seconds,
        "gate_evidence_age_seconds": gate_age,
        "static_readiness_age_seconds": static_age,
        "offline_release_age_seconds": release_age,
    },
    "commit_checks": {
        "current": {"branch": current_branch, "commit": current_commit},
        "gate_evidence_commit": gate_commit,
        "static_readiness_commit": static_commit,
        "offline_release_commit": release_commit,
    },
    "interface_checks": {
        "expected": expected_interface,
        "evidence": static_interface,
        "present": interface_present,
        "operstate": interface_state,
        "matches": interface_matches,
        "status": "PASS" if interface_ok else "BLOCKED",
    },
    "contract": {
        "version": manifest["version"],
        "publish_control": manifest["default_policy"]["publish_control"],
        "read_only_topics": manifest["observed_read_only_topics"],
        "control_candidates_for_bridge": control_candidates,
    },
    "physical_stop_protocol": {
        "version": stop_protocol["version"],
        "status": stop_protocol["status"],
        "layers": stop_protocol["stop_layers"],
    },
    "gate_evidence": gate_report,
    "gate_evidence_error": gate_report_error,
    "latest_static_readiness": latest_static_readiness,
    "static_readiness": static_report,
    "latest_voice_session": latest_voice_session,
    "latest_offline_release": offline_release,
    "offline_release_path": str(release_path),
    "next_required_steps": [
        "connect Go2 by Ethernet and run go2_lab_day.sh static-readiness --require-pass",
        "record read-only observability with go2_lab_day.sh record-readonly",
        "validate physical/vendor stop with supervisor present",
        "record supervised gate evidence",
        "only then switch UnitreeRealRuntime from audit_log to a validated ros2_topic bridge",
    ],
}

json_path = output_dir / "readiness_report.json"
txt_path = output_dir / "readiness_report.txt"
json_path.write_text(json.dumps(report, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
txt_path.write_text(
    "\n".join(
        [
            "Go2 lab readiness report",
            f"status={report['status']}",
            f"reason={report['reason']}",
            f"physical_motion_allowed={report['physical_motion_allowed']}",
            f"physical_motion_status={report['physical_motion_status']}",
            f"activation_effect={report['activation_effect']}",
            f"report={json_path}",
        ]
    )
    + "\n",
    encoding="utf-8",
)
latest_pointer = output_root / "readiness_report_latest.txt"
temporary_pointer = latest_pointer.with_name(f".{latest_pointer.name}.{os.getpid()}.tmp")
temporary_pointer.write_text(str(output_dir) + "\n", encoding="utf-8")
temporary_pointer.replace(latest_pointer)
print(json.dumps(report, indent=2, ensure_ascii=True))
if readiness_status == "READY_FOR_READ_ONLY_LAB_SESSION":
    print(f"[PASS] Informe readiness Go2: {json_path}", file=sys.stderr)
else:
    print(
        f"[{readiness_status}] Informe readiness Go2: {json_path} ({report['reason']})",
        file=sys.stderr,
    )
    raise SystemExit(1)
PY
