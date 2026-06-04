#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tmp_root="$(mktemp -d "${TMPDIR:-/tmp}/tfg-go2-gates.XXXXXX")"
trap 'rm -rf "$tmp_root"' EXIT

export TFG_GO2_GATE_EVIDENCE_ROOT="$tmp_root"
script="$repo_root/scripts/go2_lab_gate_evidence.sh"

"$script" init \
  --session offline-rehearsal \
  --operator smoke \
  --note "Offline rehearsal only; no physical validation." >/dev/null

"$script" record \
  --session offline-rehearsal \
  --gate supervisor_present \
  --status PENDING \
  --operator smoke \
  --note "No supervisor and no robot in offline smoke." >/dev/null

if "$script" record \
  --session offline-rehearsal \
  --gate physical_stop_path_validated \
  --status PASS \
  --operator smoke \
  --witness smoke \
  --evidence "$tmp_root/missing-evidence.txt" >/dev/null 2>&1; then
  echo "[FAIL] Un PASS fisico sin evidencia existente fue aceptado." >&2
  exit 1
fi

"$script" report --session offline-rehearsal >"$tmp_root/report.json"

"${PYTHON:-$repo_root/.venv/bin/python}" - "$tmp_root/report.json" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path


report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert report["all_required_evidence_passed"] is False
assert report["ready_for_adapter_implementation_review"] is False
assert report["control_publish_remains_disabled"] is True
assert report["activation_effect"] == "none"
status_by_id = {item["id"]: item["status"] for item in report["gates"]}
assert status_by_id["supervisor_present"] == "PENDING"
assert all(status != "PASS" for status in status_by_id.values())
print("[PASS] workflow de evidencia Go2: append-only, sin auto-PASS y sin activacion fisica")
PY
