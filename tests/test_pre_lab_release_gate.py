from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/validate_pre_lab_release_gate.sh"


def test_gate_loads_prepared_go2_interface_before_selecting_default() -> None:
    content = SCRIPT.read_text(encoding="utf-8")

    profile = 'go2_lab_env="${TFG_ROS_LAB_ENV:-$HOME/.config/tfg/ros_lab.env}"'
    source = 'source "$go2_lab_env"'
    interface = 'interface="${TFG_GO2_INTERFACE:-enp2s0}"'
    assert profile in content
    assert source in content
    assert content.index(profile) < content.index(source) < content.index(interface)


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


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


def _timestamp(*, stale: bool = False) -> str:
    value = datetime.now(timezone.utc)
    if stale:
        value -= timedelta(minutes=10)
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


@pytest.fixture
def pre_lab_repo(tmp_path: Path) -> dict[str, object]:
    repo = tmp_path / "repo"
    scripts = repo / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy2(SCRIPT, scripts / SCRIPT.name)
    _write(repo / ".gitignore", "var/\n")

    _write(
        scripts / "smoke_go2_lab_safe_rehearsal.sh",
        """#!/usr/bin/env bash
set -euo pipefail
mkdir -p var/go2_lab_safe
printf 'called\n' >var/go2_lab_safe/rehearsal.called
cat >var/go2_lab_safe/rehearsal_summary.json <<'JSON'
{"status":"PASS","profile":"HARDWARE_SAFE_LAB","real_motion_enabled":false,"stages":["safe"],"kit":["ball"]}
JSON
""",
    )
    _write(
        scripts / "go2_lab_static_readiness.sh",
        """#!/usr/bin/env bash
set -euo pipefail
mkdir -p var/go2_lab_safe
printf '%s\n' "$*" >var/go2_lab_safe/static.args
"$PYTHON" - <<'PY'
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess

commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
critical = os.getenv("TFG_TEST_STATIC_CRITICAL_STATUS", "PASS")
names = [
    "contract_manifest",
    "cyclonedds",
    "ros_network_scope",
    "interface_present",
    "ros_graph_readonly",
    "no_motion_policy",
]
statuses = {name: "PASS" for name in names}
statuses["ros_graph_readonly"] = "WARN"
statuses["contract_manifest"] = critical
report = {
    "schema": "tfg.go2-static-readiness.v2",
    "status": "WARN",
    "complete": False,
    "scope": "go2_read_only_static_readiness_no_motion",
    "recorded_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    "git": {"branch": "fixture", "commit": commit},
    "freshness": {"age_seconds": 0, "max_age_seconds": 300, "is_fresh": True},
    "required_checks": names,
    "required_results": [{"name": name, "status": statuses[name]} for name in names],
    "integrity": {
        "required_order_valid": True,
        "missing_checks": [],
        "duplicate_checks": [],
        "unexpected_checks": [],
        "non_pass_checks": [name for name in names if statuses[name] != "PASS"],
        "git_commit_present": True,
        "timestamps_fresh": True,
    },
    "activation_effect": "none",
    "termination_signal": None,
}
Path("var/go2_lab_safe/static_readiness_latest.json").write_text(json.dumps(report) + "\\n", encoding="utf-8")
PY
""",
    )
    _write(
        scripts / "audit_final_delivery_pack.sh",
        """#!/usr/bin/env bash
set -euo pipefail
output=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --output) output="$2"; shift 2 ;;
    --max-age) shift 2 ;;
    *) exit 2 ;;
  esac
done
OUTPUT="$output" "$PYTHON" - <<'PY'
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess

commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
report = {
    "schema": "tfg.final-delivery-pack.v1",
    "status": "PASS",
    "complete": True,
    "recorded_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    "git": {"commit": commit, "final_commit": commit, "tracked_worktree_clean": True},
    "freshness": {"age_seconds": 0, "max_age_seconds": 300, "is_fresh": True},
    "required_checks": ["documents"],
    "required_results": [{"name": "documents", "status": "PASS"}],
    "safety": {
        "activation_effect": "none",
        "physical_motion_allowed": False,
        "physical_or_presential_gates_required": True,
        "physical_or_presential_gates_satisfied": False,
        "physical_or_presential_gates_required_for_this_scope": False,
        "physical_or_presential_gates_status": "DEFERRED_TO_SUPERVISED_LAB",
    },
}
path = Path(os.environ["OUTPUT"])
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(report) + "\\n", encoding="utf-8")
PY
""",
    )
    for name in (
        "smoke_semantic_interpreter_contract.sh",
        "smoke_hri_semantic_schema.sh",
        "smoke_perception_inventory.sh",
        "smoke_scan_first_contract.sh",
    ):
        _write(
            scripts / name,
            """#!/usr/bin/env bash
set -euo pipefail
name="$(basename "$0")"
mkdir -p var/pre_lab_contracts
printf '%s|%s|%s|%s|%s|%s\n' \
  "$TFG_TARGET_MODE" "$TFG_GO2_REAL_MOTION_ENABLE" "$TFG_GO2_BRIDGE_ARMED" \
  "$TFG_GO2_COMMAND_TRANSPORT" "$VOICE_GATEWAY_USE_ROS_ORCHESTRATOR" \
  "$TFG_GO2_ROBOT_IP" >"var/pre_lab_contracts/$name.env"
touch "var/pre_lab_contracts/$name.called"
[[ "${TFG_TEST_FAIL_COMMAND:-}" != "$name" ]]
""",
        )
    _write(
        scripts / "audit_perception_inventory_contract.sh",
        """#!/usr/bin/env bash
set -euo pipefail
output=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --output-json) output="$2"; shift 2 ;;
    --generate-lab-discovery|--require-localized) shift ;;
    --seed|--min-objects|--max-objects|--mode) shift 2 ;;
    *) exit 2 ;;
  esac
done
[[ -n "$output" ]]
mkdir -p var/pre_lab_contracts
printf '%s\n' "$*" >var/pre_lab_contracts/perception.args
touch var/pre_lab_contracts/audit_perception_inventory_contract.sh.called
OUTPUT="$output" "$PYTHON" - <<'PY'
import json
import os
from pathlib import Path

payload = {
    "schema": "tfg.perception.inventory-audit.v1",
    "ok": os.getenv("TFG_TEST_INVALID_PERCEPTION_AUDIT") != "1",
    "mode": "hardware",
    "requirements": {"require_localized": True, "require_scan_ready": True},
    "scan_gate": {"ready": True},
    "issues": [],
}
if not payload["ok"]:
    payload["issues"] = [{"severity": "error", "code": "fixture_invalid"}]
path = Path(os.environ["OUTPUT"])
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(payload) + "\\n", encoding="utf-8")
PY
""",
    )
    _write(
        scripts / "smoke_v2_desktop_launchers.sh",
        """#!/usr/bin/env bash
set -euo pipefail
[[ "$*" == "--installed" ]]
mkdir -p var/pre_lab_contracts
printf '%s\n' "$*" >var/pre_lab_contracts/desktop.args
touch var/pre_lab_contracts/smoke_v2_desktop_launchers.sh.called
[[ "${TFG_TEST_FAIL_COMMAND:-}" != "smoke_v2_desktop_launchers.sh" ]]
""",
    )
    for path in scripts.glob("*.sh"):
        path.chmod(0o755)

    assert _run("git", "init", "-q", cwd=repo).returncode == 0
    assert (
        _run(
            "git", "config", "user.email", "tests@example.invalid", cwd=repo
        ).returncode
        == 0
    )
    assert _run("git", "config", "user.name", "Pre Lab Tests", cwd=repo).returncode == 0
    assert _run("git", "add", ".", cwd=repo).returncode == 0
    assert _run("git", "commit", "-qm", "fixture", cwd=repo).returncode == 0
    commit = _run("git", "rev-parse", "HEAD", cwd=repo).stdout.strip()
    return {"repo": repo, "commit": commit}


def _simulation(commit: str, *, stale: bool = False) -> dict[str, object]:
    names = ["pytest_full", "validate_hri_offline_release", "graphical_control_center"]
    return {
        "schema": "tfg.simulation-release.v2",
        "status": "PASS",
        "complete": True,
        "scope": "ubuntu_native_simulation_no_physical_robot",
        "recorded_at": _timestamp(stale=stale),
        "git": {
            "branch": "fixture",
            "commit": commit,
            "final_commit": commit,
            "clean_at_end": True,
        },
        "freshness": {"age_seconds": 0, "max_age_seconds": 300, "is_fresh": True},
        "graphical_required": True,
        "required_checks": names,
        "required_results": [{"name": name, "status": "PASS"} for name in names],
        "checks": [{"name": name, "status": "PASS"} for name in names],
        "integrity": {
            "required_order_valid": True,
            "missing_checks": [],
            "duplicate_checks": [],
            "unexpected_checks": [],
            "non_pass_checks": [],
            "git_commit_present": True,
            "git_state_final_valid": True,
            "graphical_evidence_valid": True,
            "timestamps_fresh": True,
        },
        "termination_signal": None,
    }


def _execute(
    fixture: dict[str, object],
    simulation: dict[str, object],
    *,
    env: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str], dict[str, object]]:
    repo = fixture["repo"]
    assert isinstance(repo, Path)
    simulation_path = repo / "var/simulation_release/latest.json"
    simulation_path.parent.mkdir(parents=True, exist_ok=True)
    simulation_path.write_text(json.dumps(simulation) + "\n", encoding="utf-8")
    output = repo / "var/pre_lab_release/latest.json"
    completed = _run(
        "bash",
        str(repo / "scripts" / SCRIPT.name),
        "--simulation-evidence",
        str(simulation_path),
        "--output",
        str(output),
        "--interface",
        "lo",
        cwd=repo,
        env=env,
    )
    return completed, json.loads(output.read_text(encoding="utf-8"))


def test_pre_lab_gate_combines_current_evidence_without_physical_authorization(
    pre_lab_repo: dict[str, object],
) -> None:
    commit = pre_lab_repo["commit"]
    assert isinstance(commit, str)

    completed, report = _execute(pre_lab_repo, _simulation(commit))

    assert completed.returncode == 0, completed.stderr
    assert report["schema"] == "tfg.pre-lab-release-gate.v1"
    assert report["status"] == "PASS"
    assert report["decision"] == "READY_FOR_LAB_REHEARSAL_NO_PHYSICAL_MOTION"
    assert report["git"]["commit"] == commit
    assert report["freshness"]["is_fresh"] is True
    assert report["safety"] == {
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
    }
    assert report["blockers"] == []
    static = report["evidence"]["go2_static_readiness"]
    assert static["status"] == "WARN"
    assert static["ros_graph_readonly"] == "WARN"
    assert static["physical_connectivity_gate"] == "DEFERRED_TO_SUPERVISED_LAB"
    repo = pre_lab_repo["repo"]
    assert isinstance(repo, Path)
    args = (repo / "var/go2_lab_safe/static.args").read_text(encoding="utf-8")
    assert args == "--interface lo --no-preflight --no-open-ufw --no-ping --no-probe\n"
    checks = {item["name"]: item for item in report["required_results"]}
    for name in (
        "semantic_guarded_activation",
        "semantic_hardware_safe_schema",
        "perception_inventory_audit",
        "perception_inventory_audit_evidence",
        "perception_inventory_contract",
        "scan_first_contract",
        "desktop_launcher_readiness",
    ):
        assert checks[name]["status"] == "PASS"
    assert (repo / "var/pre_lab_contracts/desktop.args").read_text(
        encoding="utf-8"
    ) == ("--installed\n")
    expected_profiles = {
        "smoke_semantic_interpreter_contract.sh": "HARDWARE",
        "smoke_hri_semantic_schema.sh": "HARDWARE",
        "smoke_perception_inventory.sh": "SIMULATION",
        "smoke_scan_first_contract.sh": "SIMULATION",
    }
    for name, profile in expected_profiles.items():
        assert (repo / f"var/pre_lab_contracts/{name}.env").read_text(
            encoding="utf-8"
        ) == (f"{profile}|0|0|audit_log|0|\n")


@pytest.mark.parametrize(
    "mutation",
    [
        lambda payload: payload.update(schema="wrong.schema"),
        lambda payload: payload.update(status="FAIL", complete=False),
        lambda payload: payload["git"].update(commit="0" * 40),
    ],
)
def test_pre_lab_gate_fails_before_rehearsal_for_invalid_simulation_evidence(
    pre_lab_repo: dict[str, object], mutation: object
) -> None:
    commit = pre_lab_repo["commit"]
    repo = pre_lab_repo["repo"]
    assert isinstance(commit, str)
    assert isinstance(repo, Path)
    simulation = _simulation(commit)
    mutation(simulation)  # type: ignore[operator]

    completed, report = _execute(pre_lab_repo, simulation)

    assert completed.returncode == 1
    assert report["status"] == "FAIL"
    assert not (repo / "var/go2_lab_safe/rehearsal.called").exists()


def test_pre_lab_gate_rejects_stale_simulation_evidence(
    pre_lab_repo: dict[str, object],
) -> None:
    commit = pre_lab_repo["commit"]
    assert isinstance(commit, str)

    completed, report = _execute(pre_lab_repo, _simulation(commit, stale=True))

    assert completed.returncode == 1
    check = {item["name"]: item for item in report["required_results"]}
    assert check["final_simulation_release"]["status"] == "FAIL"


def test_pre_lab_gate_rejects_failed_static_safety_contract(
    pre_lab_repo: dict[str, object],
) -> None:
    commit = pre_lab_repo["commit"]
    assert isinstance(commit, str)
    env = os.environ.copy()
    env["TFG_TEST_STATIC_CRITICAL_STATUS"] = "FAIL"

    completed, report = _execute(pre_lab_repo, _simulation(commit), env=env)

    assert completed.returncode == 1
    check = {item["name"]: item for item in report["required_results"]}
    assert check["go2_static_readiness_evidence"]["status"] == "FAIL"


def test_pre_lab_gate_reports_invalid_perception_evidence_without_motion(
    pre_lab_repo: dict[str, object],
) -> None:
    commit = pre_lab_repo["commit"]
    repo = pre_lab_repo["repo"]
    assert isinstance(commit, str)
    assert isinstance(repo, Path)
    env = os.environ.copy()
    env["TFG_TEST_INVALID_PERCEPTION_AUDIT"] = "1"

    completed, report = _execute(pre_lab_repo, _simulation(commit), env=env)

    assert completed.returncode == 1
    check = {item["name"]: item for item in report["required_results"]}
    assert check["perception_inventory_audit_evidence"]["status"] == "FAIL"
    assert {item["name"] for item in report["blockers"]} >= {
        "perception_inventory_audit_evidence"
    }
    assert (
        repo / "var/pre_lab_contracts/smoke_v2_desktop_launchers.sh.called"
    ).exists()
    assert (repo / "var/pre_lab_contracts/smoke_scan_first_contract.sh.env").read_text(
        encoding="utf-8"
    ) == "SIMULATION|0|0|audit_log|0|\n"


def test_pre_lab_gate_rejects_untracked_source_before_rehearsal(
    pre_lab_repo: dict[str, object],
) -> None:
    commit = pre_lab_repo["commit"]
    repo = pre_lab_repo["repo"]
    assert isinstance(commit, str)
    assert isinstance(repo, Path)
    _write(repo / "unexpected_runtime.py", "raise RuntimeError('untracked')\n")

    completed, report = _execute(pre_lab_repo, _simulation(commit))

    assert completed.returncode == 1
    checks = {item["name"]: item for item in report["required_results"]}
    assert checks["git_state_initial"]["status"] == "FAIL"
    assert "unexpected_runtime.py" in "\n".join(
        checks["git_state_initial"]["worktree_status"]
    )
    assert not (repo / "var/go2_lab_safe/rehearsal.called").exists()


def test_pre_lab_gate_source_excludes_actuating_and_presential_gates() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    assert 'root / "scripts/validate_simulation_release.sh"' not in source
    assert "go2_lab_readiness_report.sh" not in source
    assert "go2_lab_gate_evidence.sh" not in source
    assert "--configure" not in source
    assert "--bridge-preflight" not in source
    assert '"--no-probe"' in source
    assert '"--no-ping"' in source
    assert '"--no-preflight"' in source
    assert '"TFG_GO2_REAL_MOTION_ENABLE": "0"' in source
    assert '"TFG_GO2_BRIDGE_ARMED": "0"' in source
    assert '"TFG_GO2_COMMAND_TRANSPORT": "audit_log"' in source
    assert "smoke_semantic_interpreter_contract.sh" in source
    assert "smoke_hri_semantic_schema.sh" in source
    assert "audit_perception_inventory_contract.sh" in source
    assert "smoke_scan_first_contract.sh" in source
    assert '"--installed"' in source
    assert "pkill" not in source
    assert "killall" not in source
