#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tmp_root="$(mktemp -d "${TMPDIR:-/tmp}/tfg-go2-readiness.XXXXXX")"
trap 'rm -rf "$tmp_root"' EXIT

export TFG_GO2_GATE_EVIDENCE_ROOT="$tmp_root/gates"
cat >"$tmp_root/offline-release.json" <<'JSON'
{
  "version": "2026.05.hri-offline-release-v1",
  "status": "PASS",
  "scope": "offline_hri_no_robot_no_ros_gui",
  "checks": [{"name": "smoke", "status": "PASS"}]
}
JSON
export TFG_HRI_OFFLINE_RELEASE_LATEST="$tmp_root/offline-release.json"

"$repo_root/scripts/go2_lab_gate_evidence.sh" init \
  --session readiness-smoke \
  --operator smoke \
  --note "Offline readiness smoke." >/dev/null

"$repo_root/scripts/go2_lab_readiness_report.sh" \
  --session readiness-smoke >"$tmp_root/report.json"

"${PYTHON:-$repo_root/.venv/bin/python}" - "$tmp_root/report.json" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path


report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert report["status"] == "READY_FOR_READ_ONLY_LAB_SESSION"
assert report["physical_motion_allowed"] is False
assert report["activation_effect"] == "none"
assert report["physical_motion_status"] == "BLOCKED_PENDING_SUPERVISED_GATES"
assert report["contract"]["publish_control"] is False
assert "/arm_Command" in report["contract"]["control_candidates_for_bridge"]
assert "/arm_Command" not in report["contract"]["read_only_topics"]
assert report["latest_offline_release"]["status"] == "PASS"
assert report["latest_offline_release"]["scope"] == "offline_hri_no_robot_no_ros_gui"
print("[PASS] informe integrado Go2: read-only listo y movimiento fisico bloqueado")
PY
