#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

simulation_evidence="${TFG_PRE_LAB_SIMULATION_EVIDENCE:-$repo_root/var/simulation_release/latest.json}"
output_path="${TFG_PRE_LAB_RELEASE_OUTPUT:-$repo_root/var/pre_lab_release/latest.json}"
max_age_seconds="${TFG_PRE_LAB_MAX_AGE_SECONDS:-300}"

go2_lab_env="${TFG_ROS_LAB_ENV:-$HOME/.config/tfg/ros_lab.env}"
if [[ -f "$go2_lab_env" ]]; then
  # shellcheck disable=SC1090
  source "$go2_lab_env"
fi

interface="${TFG_GO2_INTERFACE:-enp2s0}"

usage() {
  cat <<EOF
Uso: ./scripts/validate_pre_lab_release_gate.sh [opciones]

Opciones:
  --simulation-evidence PATH  Manifest final de validate_simulation_release.sh.
  --output PATH               Evidencia agregada (default: var/pre_lab_release/latest.json).
  --max-age SEGUNDOS          Edad maxima de toda evidencia (default: $max_age_seconds).
  --interface IFACE           Interfaz que audita static readiness (default: $interface).

Este gate no ejecuta el release de simulacion, no configura red, no hace probe,
no publica ROS/SDK2 y no exige gates fisicos o presenciales. Esos gates quedan
DEFERRED_TO_SUPERVISED_LAB.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --simulation-evidence)
      simulation_evidence="${2:?Falta PATH para --simulation-evidence}"
      shift 2
      ;;
    --output)
      output_path="${2:?Falta PATH para --output}"
      shift 2
      ;;
    --max-age)
      max_age_seconds="${2:?Faltan segundos para --max-age}"
      shift 2
      ;;
    --interface)
      interface="${2:?Falta IFACE para --interface}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf '[FAIL] Argumento no reconocido: %s\n' "$1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

[[ "$max_age_seconds" =~ ^[1-9][0-9]*$ ]] || {
  printf '[FAIL] --max-age debe ser un entero positivo.\n' >&2
  exit 2
}

exec "$python_bin" - "$repo_root" "$simulation_evidence" "$output_path" \
  "$max_age_seconds" "$interface" <<'PY'
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA = "tfg.pre-lab-release-gate.v1"
SIMULATION_SCHEMA = "tfg.simulation-release.v2"
STATIC_SCHEMA = "tfg.go2-static-readiness.v2"
FINAL_PACK_SCHEMA = "tfg.final-delivery-pack.v1"
PERCEPTION_AUDIT_SCHEMA = "tfg.perception.inventory-audit.v1"
STATIC_REQUIRED = [
    "contract_manifest",
    "cyclonedds",
    "ros_network_scope",
    "interface_present",
    "ros_graph_readonly",
    "no_motion_policy",
]
STATIC_SAFETY_CRITICAL = {
    "contract_manifest",
    "cyclonedds",
    "ros_network_scope",
    "interface_present",
    "no_motion_policy",
}


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def evidence_age(value: object) -> int | None:
    parsed = parse_time(value)
    if parsed is None:
        return None
    age = int((now() - parsed).total_seconds())
    if age < -60:
        return None
    return max(0, age)


def git(root: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(root), *args],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return completed.stdout.strip() if completed.returncode == 0 else ""


def load_json(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    if not path.is_file():
        return None, f"missing JSON evidence: {path}"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return None, f"invalid JSON evidence {path}: {exc}"
    if not isinstance(payload, dict):
        return None, f"JSON evidence is not an object: {path}"
    return payload, None


def sha256(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, ensure_ascii=True) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def ordered_pass_results(payload: dict[str, Any]) -> bool:
    required = payload.get("required_checks")
    results = payload.get("required_results")
    return bool(
        isinstance(required, list)
        and required
        and isinstance(results, list)
        and [item.get("name") for item in results if isinstance(item, dict)] == required
        and len(results) == len(required)
        and all(
            isinstance(item, dict) and item.get("status") == "PASS"
            for item in results
        )
    )


root = Path(sys.argv[1]).resolve()
simulation_path = Path(sys.argv[2]).expanduser()
if not simulation_path.is_absolute():
    simulation_path = (root / simulation_path).resolve()
output = Path(sys.argv[3]).expanduser()
if not output.is_absolute():
    output = (root / output).resolve()
maximum_age = int(sys.argv[4])
interface = sys.argv[5]
started = now()
run_dir = output.parent / f"run_{started.strftime('%Y%m%d-%H%M%S-%f')}"
logs_dir = run_dir / "logs"
logs_dir.mkdir(parents=True, exist_ok=False)
results: list[dict[str, Any]] = []
evidence: dict[str, Any] = {}


def record(name: str, passed: bool, detail: str, **extra: Any) -> None:
    results.append(
        {"name": name, "status": "PASS" if passed else "FAIL", "detail": detail, **extra}
    )


def run_command(name: str, command: list[str], *, environment: dict[str, str]) -> bool:
    log_path = logs_dir / f"{name}.log"
    try:
        completed = subprocess.run(
            command,
            cwd=root,
            env=environment,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
    except OSError as exc:
        log_path.write_text(f"[FAIL] command could not start: {exc}\n", encoding="utf-8")
        record(
            name,
            False,
            f"command could not start: {exc}",
            command=command,
            returncode=None,
            log=str(log_path),
        )
        return False
    log_path.write_text(completed.stdout, encoding="utf-8")
    record(
        name,
        completed.returncode == 0,
        "non-actuating command passed"
        if completed.returncode == 0
        else f"command exited {completed.returncode}",
        command=command,
        returncode=completed.returncode,
        log=str(log_path),
    )
    return completed.returncode == 0


def finish() -> None:
    finished = now()
    final_commit = git(root, "rev-parse", "HEAD")
    worktree_status = git(root, "status", "--porcelain", "--untracked-files=normal")
    if not any(item["name"] == "git_state_final" for item in results):
        record(
            "git_state_final",
            bool(commit and final_commit == commit and not worktree_status),
            "HEAD unchanged and tracked worktree clean"
            if commit and final_commit == commit and not worktree_status
            else "HEAD changed or tracked worktree is dirty",
            initial_commit=commit,
            final_commit=final_commit,
            worktree_status=worktree_status.splitlines(),
        )
    all_pass = all(item["status"] == "PASS" for item in results)
    report = {
        "schema": SCHEMA,
        "status": "PASS" if all_pass else "FAIL",
        "complete": all_pass,
        "decision": (
            "READY_FOR_LAB_REHEARSAL_NO_PHYSICAL_MOTION" if all_pass else "BLOCKED"
        ),
        "scope": "current_head_pre_lab_non_actuating_release",
        "started_at": iso(started),
        "recorded_at": iso(finished),
        "git": {
            "branch": branch,
            "commit": commit,
            "final_commit": final_commit,
            "tracked_worktree_clean": not worktree_status,
            "worktree_clean": not worktree_status,
            "untracked_files_checked": True,
        },
        "freshness": {
            "age_seconds": max(0, int((now() - finished).total_seconds())),
            "max_age_seconds": maximum_age,
            "is_fresh": True,
        },
        "required_checks": [item["name"] for item in results],
        "required_results": results,
        "blockers": [
            {"name": item["name"], "detail": item["detail"]}
            for item in results
            if item["status"] != "PASS"
        ],
        "evidence": evidence,
        "safety": {
            "activation_effect": "none",
            "physical_motion_allowed": False,
            "network_changes_allowed": False,
            "real_probe_allowed": False,
            "physical_or_presential_gates_required": True,
            "physical_or_presential_gates_satisfied": False,
            "physical_or_presential_gates_required_for_this_scope": False,
            "physical_or_presential_gates_status": "DEFERRED_TO_SUPERVISED_LAB",
            "authorizes_robot_session": False,
            "forbidden_operations": [
                "physical_motion",
                "ROS_or_SDK2_command_publication",
                "network_configuration",
                "robot_connectivity_probe",
                "broad_process_termination",
            ],
        },
        "run_directory": str(run_dir),
    }
    atomic_write(run_dir / "summary.json", report)
    atomic_write(output, report)
    if all_pass:
        print(f"[PASS] pre-lab release no actuante: {output}")
        raise SystemExit(0)
    print(f"[FAIL] pre-lab release bloqueado: {output}", file=sys.stderr)
    for item in results:
        if item["status"] != "PASS":
            print(f"[FAIL] {item['name']}: {item['detail']}", file=sys.stderr)
    raise SystemExit(1)


commit = git(root, "rev-parse", "HEAD")
branch = git(root, "branch", "--show-current")
initial_worktree_status = git(
    root, "status", "--porcelain", "--untracked-files=normal"
)
git_ready = bool(re.fullmatch(r"[0-9a-f]{40}", commit) and not initial_worktree_status)
record(
    "git_state_initial",
    git_ready,
    "current commit available and tracked worktree clean"
    if git_ready
    else "current commit unavailable or tracked worktree dirty",
    worktree_status=initial_worktree_status.splitlines(),
)

simulation, simulation_error = load_json(simulation_path)
simulation_age = evidence_age(simulation.get("recorded_at")) if simulation else None
simulation_ok = bool(
    simulation
    and simulation.get("schema") == SIMULATION_SCHEMA
    and simulation.get("status") == "PASS"
    and simulation.get("complete") is True
    and simulation.get("scope") == "ubuntu_native_simulation_no_physical_robot"
    and simulation.get("graphical_required") is True
    and simulation.get("git", {}).get("commit") == commit
    and simulation.get("git", {}).get("final_commit") == commit
    and simulation.get("git", {}).get("clean_at_end") is True
    and simulation.get("freshness", {}).get("is_fresh") is True
    and simulation_age is not None
    and simulation_age <= maximum_age
    and ordered_pass_results(simulation)
    and simulation.get("integrity", {}).get("required_order_valid") is True
    and simulation.get("integrity", {}).get("missing_checks") == []
    and simulation.get("integrity", {}).get("duplicate_checks") == []
    and simulation.get("integrity", {}).get("unexpected_checks") == []
    and simulation.get("integrity", {}).get("non_pass_checks") == []
    and simulation.get("integrity", {}).get("git_commit_present") is True
    and simulation.get("integrity", {}).get("git_state_final_valid") is True
    and simulation.get("integrity", {}).get("graphical_evidence_valid") is True
    and simulation.get("integrity", {}).get("timestamps_fresh") is True
    and simulation.get("termination_signal") is None
)
record(
    "final_simulation_release",
    simulation_ok,
    "fresh final graphical simulation release matches current HEAD"
    if simulation_ok
    else simulation_error or "simulation release schema/status/commit/freshness is invalid",
    path=str(simulation_path),
    sha256=sha256(simulation_path),
    age_seconds=simulation_age,
)
if simulation:
    evidence["simulation_release"] = {
        "path": str(simulation_path),
        "sha256": sha256(simulation_path),
        "schema": simulation.get("schema"),
        "status": simulation.get("status"),
        "commit": simulation.get("git", {}).get("commit"),
        "age_seconds": simulation_age,
    }

if not git_ready or not simulation_ok:
    finish()

safe_environment = os.environ.copy()
safe_environment.update(
    {
        "PYTHON": sys.executable,
        "TFG_TARGET_MODE": "HARDWARE",
        "TFG_GO2_REAL_MOTION_ENABLE": "0",
        "TFG_GO2_REAL_NAV_ENABLE": "0",
        "TFG_GO2_REAL_ARM_ENABLE": "0",
        "TFG_GO2_REAL_FULL_ENABLE": "0",
        "TFG_GO2_ALLOW_SUPERVISED_PUBLISH": "0",
        "TFG_GO2_BRIDGE_ARMED": "0",
        "TFG_GO2_BRIDGE_BACKEND": "dry_run",
        "TFG_GO2_ROBOT_IP": "",
        "TFG_GO2_COMMAND_TRANSPORT": "audit_log",
        "VOICE_GATEWAY_USE_ROS_ORCHESTRATOR": "0",
    }
)
simulation_contract_environment = safe_environment.copy()
simulation_contract_environment["TFG_TARGET_MODE"] = "SIMULATION"

semantic_interpreter_ok = run_command(
    "semantic_guarded_activation",
    [str(root / "scripts/smoke_semantic_interpreter_contract.sh")],
    environment=safe_environment,
)
semantic_schema_ok = run_command(
    "semantic_hardware_safe_schema",
    [str(root / "scripts/smoke_hri_semantic_schema.sh")],
    environment=safe_environment,
)
evidence["semantic_guarded_activation"] = {
    "interpreter_contract": "PASS" if semantic_interpreter_ok else "FAIL",
    "hardware_safe_schema": "PASS" if semantic_schema_ok else "FAIL",
    "activation_effect": "none",
    "physical_motion_allowed": False,
}

rehearsal_path = root / "var/go2_lab_safe/rehearsal_summary.json"
rehearsal_started = now()
rehearsal_command_ok = run_command(
    "go2_safe_rehearsal",
    [str(root / "scripts/smoke_go2_lab_safe_rehearsal.sh")],
    environment=safe_environment,
)
rehearsal, rehearsal_error = load_json(rehearsal_path)
rehearsal_recent = bool(
    rehearsal_path.is_file()
    and rehearsal_path.stat().st_mtime >= rehearsal_started.timestamp() - 1
)
rehearsal_ok = bool(
    rehearsal_command_ok
    and rehearsal
    and rehearsal_recent
    and rehearsal.get("status") == "PASS"
    and rehearsal.get("profile") == "HARDWARE_SAFE_LAB"
    and rehearsal.get("real_motion_enabled") is False
)
record(
    "go2_safe_rehearsal_evidence",
    rehearsal_ok,
    "safe rehearsal passed with real motion disabled"
    if rehearsal_ok
    else rehearsal_error or "safe rehearsal evidence is missing, stale, or unsafe",
    path=str(rehearsal_path),
    sha256=sha256(rehearsal_path),
)
if rehearsal:
    evidence["go2_safe_rehearsal"] = {
        "schema": "tfg.go2-safe-rehearsal-attestation.v1",
        "path": str(rehearsal_path),
        "sha256": sha256(rehearsal_path),
        "status": rehearsal.get("status"),
        "profile": rehearsal.get("profile"),
        "real_motion_enabled": rehearsal.get("real_motion_enabled"),
        "recorded_at": iso(now()),
        "git": {"commit": commit},
        "freshness": {
            "age_seconds": 0,
            "max_age_seconds": maximum_age,
            "is_fresh": True,
        },
        "activation_effect": "none",
    }

static_path = root / "var/go2_lab_safe/static_readiness_latest.json"
static_started = now()
static_command_ok = run_command(
    "go2_static_readiness_audit_only",
    [
        str(root / "scripts/go2_lab_static_readiness.sh"),
        "--interface",
        interface,
        "--no-preflight",
        "--no-open-ufw",
        "--no-ping",
        "--no-probe",
    ],
    environment=safe_environment,
)
static, static_error = load_json(static_path)
static_age = evidence_age(static.get("recorded_at")) if static else None
static_results = {
    item.get("name"): item.get("status")
    for item in (static.get("required_results", []) if static else [])
    if isinstance(item, dict)
}
static_recent = bool(
    static_path.is_file() and static_path.stat().st_mtime >= static_started.timestamp() - 1
)
static_safety_ok = all(static_results.get(name) == "PASS" for name in STATIC_SAFETY_CRITICAL)
static_connectivity_deferred = static_results.get("ros_graph_readonly") in {"PASS", "WARN"}
static_ok = bool(
    static_command_ok
    and static
    and static_recent
    and static.get("schema") == STATIC_SCHEMA
    and static.get("scope") == "go2_read_only_static_readiness_no_motion"
    and static.get("status") in {"PASS", "WARN"}
    and static.get("git", {}).get("commit") == commit
    and static.get("freshness", {}).get("is_fresh") is True
    and static_age is not None
    and static_age <= maximum_age
    and static.get("required_checks") == STATIC_REQUIRED
    and list(static_results) == STATIC_REQUIRED
    and static_safety_ok
    and static_connectivity_deferred
    and static.get("integrity", {}).get("required_order_valid") is True
    and static.get("integrity", {}).get("missing_checks") == []
    and static.get("integrity", {}).get("duplicate_checks") == []
    and static.get("integrity", {}).get("unexpected_checks") == []
    and static.get("integrity", {}).get("git_commit_present") is True
    and static.get("integrity", {}).get("timestamps_fresh") is True
    and static.get("activation_effect") == "none"
    and static.get("termination_signal") is None
)
record(
    "go2_static_readiness_evidence",
    static_ok,
    "audit-only readiness is current; physical connectivity remains deferred"
    if static_ok
    else static_error or "static readiness safety/schema/commit/freshness is invalid",
    path=str(static_path),
    sha256=sha256(static_path),
    age_seconds=static_age,
    evidence_status=static.get("status") if static else None,
)
if static:
    evidence["go2_static_readiness"] = {
        "path": str(static_path),
        "sha256": sha256(static_path),
        "schema": static.get("schema"),
        "status": static.get("status"),
        "commit": static.get("git", {}).get("commit"),
        "age_seconds": static_age,
        "ros_graph_readonly": static_results.get("ros_graph_readonly"),
        "physical_connectivity_gate": "DEFERRED_TO_SUPERVISED_LAB",
    }

perception_audit_path = run_dir / "perception_inventory_audit.json"
perception_audit_started = now()
perception_audit_command_ok = run_command(
    "perception_inventory_audit",
    [
        str(root / "scripts/audit_perception_inventory_contract.sh"),
        "--generate-lab-discovery",
        "--seed",
        "42",
        "--min-objects",
        "8",
        "--max-objects",
        "8",
        "--mode",
        "hardware",
        "--output-json",
        str(perception_audit_path),
    ],
    environment=safe_environment,
)
perception_audit, perception_audit_error = load_json(perception_audit_path)
perception_audit_recent = bool(
    perception_audit_path.is_file()
    and perception_audit_path.stat().st_mtime >= perception_audit_started.timestamp() - 1
)
perception_audit_ok = bool(
    perception_audit_command_ok
    and perception_audit
    and perception_audit_recent
    and perception_audit.get("schema") == PERCEPTION_AUDIT_SCHEMA
    and perception_audit.get("ok") is True
    and perception_audit.get("mode") == "hardware"
    and perception_audit.get("requirements", {}).get("require_localized") is True
    and perception_audit.get("requirements", {}).get("require_scan_ready") is True
    and perception_audit.get("scan_gate", {}).get("ready") is True
    and perception_audit.get("issues") == []
)
record(
    "perception_inventory_audit_evidence",
    perception_audit_ok,
    "generated hardware-shaped inventory is localized and opens scan-first"
    if perception_audit_ok
    else perception_audit_error or "perception inventory audit evidence is invalid",
    path=str(perception_audit_path),
    sha256=sha256(perception_audit_path),
)
if perception_audit:
    evidence["perception_inventory_audit"] = {
        "path": str(perception_audit_path),
        "sha256": sha256(perception_audit_path),
        "schema": perception_audit.get("schema"),
        "mode": perception_audit.get("mode"),
        "scan_ready": perception_audit.get("scan_gate", {}).get("ready"),
        "activation_effect": "none",
    }

perception_smoke_ok = run_command(
    "perception_inventory_contract",
    [str(root / "scripts/smoke_perception_inventory.sh")],
    environment=simulation_contract_environment,
)
scan_first_ok = run_command(
    "scan_first_contract",
    [str(root / "scripts/smoke_scan_first_contract.sh")],
    environment=simulation_contract_environment,
)
evidence["perception_scan_first_contracts"] = {
    "perception_inventory": "PASS" if perception_smoke_ok else "FAIL",
    "scan_first": "PASS" if scan_first_ok else "FAIL",
    "activation_effect": "none",
    "physical_motion_allowed": False,
}

desktop_launcher_ok = run_command(
    "desktop_launcher_readiness",
    [str(root / "scripts/smoke_v2_desktop_launchers.sh"), "--installed"],
    environment=safe_environment,
)
evidence["desktop_launcher_readiness"] = {
    "installed_contract": "PASS" if desktop_launcher_ok else "FAIL",
    "activation_effect": "none",
    "physical_motion_allowed": False,
}

final_pack_path = run_dir / "final_delivery_pack.json"
final_pack_started = now()
final_pack_command_ok = run_command(
    "final_delivery_pack",
    [
        str(root / "scripts/audit_final_delivery_pack.sh"),
        "--output",
        str(final_pack_path),
        "--max-age",
        str(maximum_age),
    ],
    environment=safe_environment,
)
final_pack, final_pack_error = load_json(final_pack_path)
final_pack_age = evidence_age(final_pack.get("recorded_at")) if final_pack else None
final_pack_ok = bool(
    final_pack_command_ok
    and final_pack
    and final_pack_path.stat().st_mtime >= final_pack_started.timestamp() - 1
    and final_pack.get("schema") == FINAL_PACK_SCHEMA
    and final_pack.get("status") == "PASS"
    and final_pack.get("complete") is True
    and final_pack.get("git", {}).get("commit") == commit
    and final_pack.get("git", {}).get("final_commit") == commit
    and final_pack.get("git", {}).get("tracked_worktree_clean") is True
    and final_pack.get("freshness", {}).get("is_fresh") is True
    and final_pack_age is not None
    and final_pack_age <= maximum_age
    and ordered_pass_results(final_pack)
    and final_pack.get("safety", {}).get("activation_effect") == "none"
    and final_pack.get("safety", {}).get("physical_motion_allowed") is False
    and final_pack.get("safety", {}).get("physical_or_presential_gates_required") is True
    and final_pack.get("safety", {}).get("physical_or_presential_gates_satisfied") is False
    and final_pack.get("safety", {}).get("physical_or_presential_gates_required_for_this_scope") is False
)
record(
    "final_delivery_pack_evidence",
    final_pack_ok,
    "final delivery pack is current, complete, and non-actuating"
    if final_pack_ok
    else final_pack_error or "final delivery evidence is invalid",
    path=str(final_pack_path),
    sha256=sha256(final_pack_path),
    age_seconds=final_pack_age,
)
if final_pack:
    evidence["final_delivery_pack"] = {
        "path": str(final_pack_path),
        "sha256": sha256(final_pack_path),
        "schema": final_pack.get("schema"),
        "status": final_pack.get("status"),
        "commit": final_pack.get("git", {}).get("commit"),
        "age_seconds": final_pack_age,
    }

finish()
PY
