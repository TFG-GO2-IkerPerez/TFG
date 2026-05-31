#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

required_files=(
  "docs/entrega/00_Indice_memoria_TFG_HRI.md"
  "docs/entrega/01_Contribuciones_y_evidencias.md"
  "docs/entrega/02_Guion_defensa_profesores.md"
  "docs/entrega/03_Diagramas_arquitectura_HRI.md"
  "docs/entrega/04_Cierre_simulacion_sin_robot.md"
  "docs/usuario/25_Reencuadre_formal_TFG_HRI.md"
  "docs/usuario/22_Asistente_proactivo_y_grafo_HRI.md"
  "docs/usuario/32_Evaluacion_usuarios_no_expertos.md"
  "config/hri/project_phase_matrix.json"
  "config/hri/non_expert_user_study_protocol.json"
  "config/lab/go2_real_adapter_contract.json"
  "config/lab/go2_physical_stop_protocol.json"
  "scripts/README.md"
  "scripts/validate_hri_offline_release.sh"
  "scripts/go2_lab_day.sh"
  "scripts/audit_hri_project_phases.sh"
  "scripts/audit_repository_structure.sh"
  "scripts/analyze_hri_user_study_results.sh"
  "docs/governance/09_script_catalog_and_layout.md"
)

for file in "${required_files[@]}"; do
  if [[ ! -s "$file" ]]; then
    echo "[FAIL] Falta artefacto de entrega: $file" >&2
    exit 1
  fi
done

grep -Fq "physical_motion_allowed=false" docs/entrega/01_Contribuciones_y_evidencias.md
grep -Fq "No se delega el control del robot a un LLM" docs/entrega/00_Indice_memoria_TFG_HRI.md
grep -Fq "Limitaciones honestas" docs/entrega/02_Guion_defensa_profesores.md
grep -Eq "flowchart|graph TD" docs/entrega/03_Diagramas_arquitectura_HRI.md
grep -Fq "LLM opcional" docs/entrega/03_Diagramas_arquitectura_HRI.md
grep -Fq "SafetySupervisor" docs/entrega/03_Diagramas_arquitectura_HRI.md
grep -Fq "physical_motion_allowed=false" docs/entrega/03_Diagramas_arquitectura_HRI.md
grep -Fq "simulacion sin robot real" docs/entrega/04_Cierre_simulacion_sin_robot.md
grep -Fq "20260531-130114" docs/entrega/04_Cierre_simulacion_sin_robot.md
grep -Fq "20260531-130742-stress" docs/entrega/04_Cierre_simulacion_sin_robot.md

"$repo_root/scripts/audit_hri_project_phases.sh" >/tmp/tfg_delivery_phase_audit.log
"$repo_root/scripts/audit_hri_user_study_protocol.sh" >/tmp/tfg_delivery_user_study_audit.log
"$repo_root/scripts/audit_repository_structure.sh" >/tmp/tfg_delivery_repo_structure_audit.log

printf '[PASS] paquete de entrega final HRI auditado\n'
