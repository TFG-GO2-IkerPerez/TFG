#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi
tmp_root="$(mktemp -d "${TMPDIR:-/tmp}/tfg-go2-readiness.XXXXXX")"
trap 'rm -rf "$tmp_root"' EXIT

operational_latest="$repo_root/var/go2_lab_safe/readiness_report_latest.txt"
operational_latest_before="missing"
if [[ -f "$operational_latest" ]]; then
  operational_latest_before="$(sha256sum "$operational_latest")"
fi

export TFG_GO2_GATE_EVIDENCE_ROOT="$tmp_root/gates"
export TFG_GO2_READINESS_OUTPUT_ROOT="$tmp_root/readiness-output"
export TFG_GO2_STATIC_READINESS_LATEST="$tmp_root/static-readiness/summary.json"
export TFG_HRI_OFFLINE_RELEASE_LATEST="$tmp_root/offline-release.json"
export TFG_GO2_INTERFACE="lo"
export TFG_GO2_READINESS_SMOKE=1

current_commit="$(git -C "$repo_root" rev-parse HEAD)"
current_branch="$(git -C "$repo_root" branch --show-current)"
recorded_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
mkdir -p "$tmp_root/static-readiness"

CURRENT_COMMIT="$current_commit" \
CURRENT_BRANCH="$current_branch" \
RECORDED_AT="$recorded_at" \
STATIC_PATH="$TFG_GO2_STATIC_READINESS_LATEST" \
RELEASE_PATH="$TFG_HRI_OFFLINE_RELEASE_LATEST" \
"$python_bin" - <<'PY'
from __future__ import annotations

import json
import os
from pathlib import Path


static_checks = [
    "contract_manifest",
    "cyclonedds",
    "ros_network_scope",
    "interface_present",
    "ros_graph_readonly",
    "no_motion_policy",
]
common = {
    "git": {
        "branch": os.environ["CURRENT_BRANCH"],
        "commit": os.environ["CURRENT_COMMIT"],
    },
    "recorded_at": os.environ["RECORDED_AT"],
    "freshness": {"age_seconds": 0, "max_age_seconds": 300, "is_fresh": True},
}
static_report = {
    "schema": "tfg.go2-static-readiness.v2",
    "status": "PASS",
    "complete": True,
    "scope": "go2_read_only_static_readiness_no_motion",
    "interface": "lo",
    "required_checks": static_checks,
    "required_results": [
        {"name": name, "status": "PASS"} for name in static_checks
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
    **common,
}
static_path = Path(os.environ["STATIC_PATH"])
static_path.write_text(json.dumps(static_report) + "\n", encoding="utf-8")
(static_path.parent / "summary.txt").write_text(
    "Go2 static readiness\nstatus=PASS\ninterface=lo\n",
    encoding="utf-8",
)

release_checks = [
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
release_report = {
    "schema": "tfg.hri-offline-release.v2",
    "version": "2026.07.hri-offline-release-v2",
    "status": "PASS",
    "complete": True,
    "scope": "offline_hri_no_robot_no_ros_gui",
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
    **common,
}
Path(os.environ["RELEASE_PATH"]).write_text(
    json.dumps(release_report) + "\n", encoding="utf-8"
)
PY

"$repo_root/scripts/go2_lab_gate_evidence.sh" init \
  --session readiness-smoke \
  --operator smoke \
  --note "Offline readiness smoke." >/dev/null

mapfile -t required_gates < <(
  "$python_bin" - "$repo_root/config/lab/go2_real_adapter_contract.json" <<'PY'
import json
import sys
from pathlib import Path

contract = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
print("\n".join(contract["profiles"]["HARDWARE_SAFE_LAB"]["required_runtime_gates"]))
PY
)
for gate_id in "${required_gates[@]}"; do
  evidence_path="$tmp_root/${gate_id}.txt"
  printf 'isolated contract evidence for %s\n' "$gate_id" >"$evidence_path"
  "$repo_root/scripts/go2_lab_gate_evidence.sh" record \
    --session readiness-smoke \
    --gate "$gate_id" \
    --status PASS \
    --operator smoke \
    --witness smoke-reviewer \
    --evidence "$evidence_path" \
    --note "Isolated smoke fixture." >/dev/null
done

set +e
"$repo_root/scripts/go2_lab_readiness_report.sh" \
  --session readiness-smoke \
  --interface lo >"$tmp_root/report.json" 2>"$tmp_root/report.stderr"
report_rc=$?
set -e
if [[ "$report_rc" -eq 0 ]]; then
  echo "[FAIL] El informe acepto evidencia smoke como READY." >&2
  exit 1
fi

"$python_bin" - "$tmp_root/report.json" "$TFG_GO2_READINESS_OUTPUT_ROOT" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path


report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
output_root = Path(sys.argv[2]).resolve()
assert report["status"] == "BLOCKED"
assert report["reason"] == "gate_provenance"
assert any(item["code"] == "gate_provenance" for item in report["reasons"])
assert report["physical_motion_allowed"] is False
assert report["activation_effect"] == "none"
assert report["physical_motion_status"] == "BLOCKED_PENDING_VALIDATED_ADAPTER"
assert report["interface_checks"]["status"] == "PASS"
assert report["commit_checks"]["gate_evidence_commit"] == report["commit_checks"]["current"]["commit"]
assert report["commit_checks"]["static_readiness_commit"] == report["commit_checks"]["current"]["commit"]
assert report["commit_checks"]["offline_release_commit"] == report["commit_checks"]["current"]["commit"]
latest = (output_root / "readiness_report_latest.txt").read_text(encoding="utf-8").strip()
assert Path(latest).resolve().is_relative_to(output_root)
assert report["contract"]["publish_control"] is False
assert "/arm_Command" not in report["contract"]["control_candidates_for_bridge"]
assert "/arm_Command" not in report["contract"]["read_only_topics"]
assert "/tfg/go2/high_level_command" in report["contract"]["control_candidates_for_bridge"]
print("[PASS] evidencia smoke bloqueada y salida latest aislada")
PY

operational_latest_after="missing"
if [[ -f "$operational_latest" ]]; then
  operational_latest_after="$(sha256sum "$operational_latest")"
fi
if [[ "$operational_latest_after" != "$operational_latest_before" ]]; then
  echo "[FAIL] El smoke modifico readiness_report_latest.txt operativo." >&2
  exit 1
fi
