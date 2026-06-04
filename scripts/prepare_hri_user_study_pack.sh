#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
protocol="$repo_root/config/hri/non_expert_user_study_protocol.json"
output_root="${TFG_HRI_USER_STUDY_ROOT:-$repo_root/var/hri_user_study}"
output_dir="$output_root/latest"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

mkdir -p "$output_dir"

"$python_bin" - "$protocol" "$output_dir" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path


protocol = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
output_dir = Path(sys.argv[2])

tasks_lines = [
    "# Pauta de prueba HRI para usuario no experto",
    "",
    "No se recogen datos personales. Usa solo un codigo anonimo de sesion.",
    "",
    "## Checklist previo",
    "",
]
for item in protocol["pre_session_checklist"]:
    tasks_lines.append(f"- [ ] {item}")
tasks_lines += ["", "## Tareas", ""]
for task in protocol["tasks"]:
    tasks_lines += [
        f"### {task['id']}",
        "",
        f"Frase: {task['prompt']}",
        "",
        f"Comportamiento esperado: {task['expected_behavior']}",
        "",
        "Criterios:",
    ]
    for criterion in task["success_criteria"]:
        tasks_lines.append(f"- {criterion}")
    tasks_lines += ["", "Resultado: PASS / FAIL / BLOQUEO_SEGURO", ""]

metrics_lines = [
    "# Hoja de metricas HRI",
    "",
    "Codigo de sesion anonimo: __________",
    "Perfil: SIMULATION / HARDWARE_SAFE_LAB_READ_ONLY",
    "",
    "| Tarea | Exito 0/1 | Clarificaciones | Seguridad explicada 0/1 | Confianza 1-5 | Naturalidad 1-5 | Notas |",
    "|---|---:|---:|---:|---:|---:|---|",
]
for task in protocol["tasks"]:
    metrics_lines.append(f"| {task['id']} | | | | | | |")
metrics_lines += ["", "## Preguntas finales", ""]
for question in protocol["post_session_questions"]:
    metrics_lines += [f"- {question}", ""]

summary = {
    "version": "2026.05.hri-user-study-pack-v1",
    "protocol_version": protocol["version"],
    "tasks": len(protocol["tasks"]),
    "metrics": [item["id"] for item in protocol["metrics"]],
    "requires_robot_hardware": protocol["scope"]["requires_robot_hardware"],
    "physical_motion_allowed": False,
}

(output_dir / "pauta_usuario_no_experto.md").write_text("\n".join(tasks_lines) + "\n", encoding="utf-8")
(output_dir / "hoja_metricas_usuario_no_experto.md").write_text("\n".join(metrics_lines) + "\n", encoding="utf-8")
(output_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
print(f"[PASS] Pack usuario no experto generado: {output_dir}")
PY
