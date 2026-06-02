#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

protocol="config/hri/non_expert_user_study_protocol.json"
python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

"$python_bin" -m json.tool "$protocol" >/dev/null

"$python_bin" - <<'PY'
from __future__ import annotations

import json
from pathlib import Path


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"[FAIL] {message}")


root = Path.cwd()
protocol = json.loads((root / "config/hri/non_expert_user_study_protocol.json").read_text(encoding="utf-8"))

expect(protocol["status"] == "PROTOCOL_READY_NO_PARTICIPANTS_RECORDED", "estado de protocolo inesperado")
expect(protocol["scope"]["requires_robot_hardware"] is False, "el estudio exige robot por defecto")
expect("enable physical movement" in protocol["scope"]["forbidden"], "no bloquea movimiento fisico")
expect("use an external LLM as robot controller" in protocol["scope"]["forbidden"], "no bloquea LLM controlador")
tasks = protocol["tasks"]
expect(len(tasks) >= 8, "faltan tareas de evaluacion")
task_ids = {task["id"] for task in tasks}
expect(len(task_ids) == len(tasks), "tareas duplicadas")
required_tasks = {
    "T01_capabilities",
    "T02_object_bottle",
    "T03_object_ball",
    "T04_unknown_object",
    "T05_marker",
    "T06_person_safety",
    "T07_emergency_stop",
    "T08_recovery",
}
expect(required_tasks <= task_ids, f"faltan tareas: {sorted(required_tasks - task_ids)}")
for task in tasks:
    expect(task["prompt"], f"tarea sin prompt: {task['id']}")
    expect(task["expected_behavior"], f"tarea sin comportamiento esperado: {task['id']}")
    expect(task["success_criteria"], f"tarea sin criterios: {task['id']}")
    expect(task["profiles"], f"tarea sin perfiles: {task['id']}")
metrics = {metric["id"] for metric in protocol["metrics"]}
expect({"task_success", "safety_explained", "confidence", "perceived_naturalness"} <= metrics, "metricas insuficientes")
thresholds = protocol["acceptance_thresholds"]
expect(0 < thresholds["minimum_task_success_rate"] <= 1, "umbral de exito invalido")
expect(thresholds["minimum_average_confidence"] >= 3.0, "umbral de confianza demasiado bajo")

print("[PASS] protocolo estudio usuarios no expertos validado")
PY
