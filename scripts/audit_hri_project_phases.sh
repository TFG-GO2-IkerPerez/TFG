#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

"$python_bin" -m json.tool config/hri/project_phase_matrix.json >/dev/null

"$python_bin" - <<'PY'
from __future__ import annotations

import json
from pathlib import Path


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"[FAIL] {message}")


root = Path.cwd()
matrix = json.loads((root / "config/hri/project_phase_matrix.json").read_text(encoding="utf-8"))
allowed_status = {"CLOSED_OFFLINE", "READY_READ_ONLY", "BLOCKED_PHYSICAL", "FUTURE_RESEARCH"}
phases = matrix["phases"]
ids = {phase["id"] for phase in phases}

expect(matrix["policy"]["external_llm_controls_robot"] is False, "LLM podria controlar robot")
expect(matrix["policy"]["hardware_motion_default"] == "blocked", "hardware no bloqueado por defecto")
expect(len(ids) == len(phases), "hay fases duplicadas")
required = {
    "F0_project_reframe",
    "F1_stable_baseline",
    "F2_proactive_dialogue_graph",
    "F3_object_ontology_affordances",
    "F4_closed_language_router",
    "F5_simulation_hri_nav2",
    "F6_go2_safe_lab_readonly",
    "F7_go2_micro_motion_real",
    "F8_real_vision_aruco",
    "F9_real_d1_moveit",
    "F10_real_mapped_navigation",
    "F11_user_study_and_final_report",
}
expect(required <= ids, f"faltan fases: {sorted(required - ids)}")

for phase in phases:
    expect(phase["status"] in allowed_status, f"estado invalido: {phase['id']}")
    expect(phase.get("evidence"), f"fase sin evidencia: {phase['id']}")
    expect(phase.get("validation"), f"fase sin validacion: {phase['id']}")
    if phase["status"] == "CLOSED_OFFLINE":
        expect(
            not phase["id"].startswith(("F7_", "F8_", "F9_", "F10_")),
            f"fase fisica cerrada sin robot: {phase['id']}",
        )
    if phase["status"] == "BLOCKED_PHYSICAL":
        expect(phase.get("blocking_condition"), f"bloqueo sin condicion: {phase['id']}")

summary = {
    "version": "2026.05.hri-project-phase-audit-v1",
    "closed_offline": sorted(phase["id"] for phase in phases if phase["status"] == "CLOSED_OFFLINE"),
    "ready_read_only": sorted(phase["id"] for phase in phases if phase["status"] == "READY_READ_ONLY"),
    "blocked_physical": sorted(phase["id"] for phase in phases if phase["status"] == "BLOCKED_PHYSICAL"),
    "future_research": sorted(phase["id"] for phase in phases if phase["status"] == "FUTURE_RESEARCH"),
    "hardware_motion_allowed": False,
}
out_dir = root / "var" / "hri_phase_audit"
out_dir.mkdir(parents=True, exist_ok=True)
(out_dir / "latest.json").write_text(json.dumps(summary, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
print("[PASS] matriz de fases HRI auditada: offline cerrado, fisico bloqueado con evidencia")
PY
