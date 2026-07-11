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
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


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


def read_text_pointer(path: Path) -> str | None:
    if not path.is_file():
        return None
    value = path.read_text(encoding="utf-8").strip()
    return value or None


def load_json_if_exists(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


root = Path(sys.argv[1]).resolve()
parser = argparse.ArgumentParser(
    description="Genera informe integrado Go2 sin publicar comandos ni habilitar movimiento."
)
parser.add_argument("--session", default="")
args = parser.parse_args(sys.argv[2:])

timestamp = now_stamp()
output_dir = root / "var" / "go2_lab_safe" / f"readiness_report_{timestamp}"
output_dir.mkdir(parents=True, exist_ok=True)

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
    gate_report = json.loads(gate_completed.stdout)
else:
    gate_report_error = (gate_completed.stderr + gate_completed.stdout).strip()

latest_static_readiness = read_text_pointer(
    root / "var" / "go2_lab_safe" / "static_readiness_latest.txt"
)
latest_voice_session = read_text_pointer(root / "var" / "go2_lab_safe" / "latest_path.txt")
release_override = os.getenv("TFG_HRI_OFFLINE_RELEASE_LATEST", "").strip()
release_path = (
    Path(release_override).expanduser().resolve()
    if release_override
    else root / "var" / "hri_offline_release" / "latest.json"
)
latest_release_report = load_json_if_exists(release_path)
if latest_release_report is None and not release_override:
    latest_release_report = load_json_if_exists(
        root / "var" / "hri_offline_release" / "latest_summary.json"
    )
manifest = json.loads((root / "config" / "lab" / "go2_real_adapter_contract.json").read_text(encoding="utf-8"))
stop_protocol = json.loads((root / "config" / "lab" / "go2_physical_stop_protocol.json").read_text(encoding="utf-8"))
control_candidates = manifest["control_candidates_for_bridge"]

all_checks_pass = all(item["status"] == "PASS" for item in checks)
gate_all_pass = bool(gate_report and gate_report.get("all_required_evidence_passed") is True)
report = {
    "version": "2026.05.go2-lab-readiness-report-v1",
    "generated_at": now_iso(),
    "status": "READY_FOR_READ_ONLY_LAB_SESSION" if all_checks_pass else "CHECKS_FAILED",
    "physical_motion_allowed": False,
    "physical_motion_status": (
        "BLOCKED_PENDING_VALIDATED_ADAPTER"
        if gate_all_pass
        else "BLOCKED_PENDING_SUPERVISED_GATES"
    ),
    "activation_effect": "none",
    "checks": checks,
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
    "latest_voice_session": latest_voice_session,
    "latest_offline_release": latest_release_report,
    "next_required_steps": [
        "connect Go2 by Ethernet and run go2_lab_day.sh static-readiness",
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
            f"physical_motion_allowed={report['physical_motion_allowed']}",
            f"physical_motion_status={report['physical_motion_status']}",
            f"activation_effect={report['activation_effect']}",
            f"report={json_path}",
        ]
    )
    + "\n",
    encoding="utf-8",
)
(root / "var" / "go2_lab_safe" / "readiness_report_latest.txt").write_text(
    str(output_dir) + "\n",
    encoding="utf-8",
)
print(json.dumps(report, indent=2, ensure_ascii=True))
print(f"[PASS] Informe readiness Go2: {json_path}", file=sys.stderr)
if not all_checks_pass:
    raise SystemExit(1)
PY
