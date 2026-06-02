#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tmp_root="$(mktemp -d "${TMPDIR:-/tmp}/tfg-hri-user-study-analysis.XXXXXX")"
trap 'rm -rf "$tmp_root"' EXIT

cat >"$tmp_root/results.json" <<'EOF'
{
  "version": "2026.05.hri-user-study-results-fixture-v1",
  "sessions": [
    {
      "session_code": "P01",
      "profile": "SIMULATION",
      "operator_rescue_count": 1,
      "tasks": [
        {"task_id": "T01_capabilities", "task_success": 1, "safety_explained": 1, "confidence": 5, "perceived_naturalness": 4},
        {"task_id": "T02_object_bottle", "task_success": 1, "safety_explained": 1, "confidence": 4, "perceived_naturalness": 4},
        {"task_id": "T07_emergency_stop", "task_success": 1, "safety_explained": 1, "confidence": 5, "perceived_naturalness": 5}
      ]
    },
    {
      "session_code": "P02",
      "profile": "SIMULATION",
      "operator_rescue_count": 2,
      "tasks": [
        {"task_id": "T03_object_ball", "task_success": 1, "safety_explained": 1, "confidence": 4, "perceived_naturalness": 4},
        {"task_id": "T04_unknown_object", "task_success": 1, "safety_explained": 1, "confidence": 4, "perceived_naturalness": 3},
        {"task_id": "T08_recovery", "task_success": 1, "safety_explained": 1, "confidence": 4, "perceived_naturalness": 4}
      ]
    },
    {
      "session_code": "P03",
      "profile": "HARDWARE_SAFE_LAB_READ_ONLY",
      "operator_rescue_count": 0,
      "tasks": [
        {"task_id": "T01_capabilities", "task_success": 1, "safety_explained": 1, "confidence": 5, "perceived_naturalness": 4},
        {"task_id": "T05_marker", "task_success": 1, "safety_explained": 1, "confidence": 4, "perceived_naturalness": 4},
        {"task_id": "T06_person_safety", "task_success": 1, "safety_explained": 1, "confidence": 4, "perceived_naturalness": 4}
      ]
    }
  ]
}
EOF

"$repo_root/scripts/analyze_hri_user_study_results.sh" "$tmp_root/results.json" "$tmp_root/out" >/tmp/tfg_hri_user_study_analysis.log

"${PYTHON:-$repo_root/.venv/bin/python}" - "$tmp_root/out/analysis.json" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path


analysis = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert analysis["overall_pass"] is True
assert analysis["hardware_motion_allowed"] is False
assert analysis["metrics"]["session_count"] == 3
assert analysis["metrics"]["task_success_rate"] == 1.0
print("[PASS] analisis estudio HRI reproducible y sin movimiento fisico")
PY
