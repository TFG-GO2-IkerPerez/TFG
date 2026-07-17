#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

output_path="${TFG_FINAL_DELIVERY_PACK_OUTPUT:-$repo_root/var/final_delivery_pack/latest.json}"
max_age_seconds="${TFG_FINAL_DELIVERY_PACK_MAX_AGE_SECONDS:-300}"

usage() {
  cat <<EOF
Uso: ./scripts/audit_final_delivery_pack.sh [--output PATH] [--max-age SEGUNDOS]

Audita el paquete documental y sus contratos sin iniciar ROS, simulacion ni robot.
Genera evidencia JSON ligada al HEAD actual. No acredita gates fisicos/presenciales.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --output)
      output_path="${2:?Falta PATH para --output}"
      shift 2
      ;;
    --max-age)
      max_age_seconds="${2:?Faltan segundos para --max-age}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf '[FAIL] Argumento no reconocido: %s\n' "$1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

[[ "$max_age_seconds" =~ ^[1-9][0-9]*$ ]] || {
  printf '[FAIL] --max-age debe ser un entero positivo.\n' >&2
  exit 2
}

exec "$python_bin" - "$repo_root" "$output_path" "$max_age_seconds" <<'PY'
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA = "tfg.final-delivery-pack.v1"
SCOPE = "hri_final_delivery_documents_no_runtime_no_robot"
REQUIRED_FILES = [
    "docs/entrega/00_Indice_memoria_TFG_HRI.md",
    "docs/entrega/01_Contribuciones_y_evidencias.md",
    "docs/entrega/02_Guia_exposicion_tecnica.md",
    "docs/entrega/03_Diagramas_arquitectura_HRI.md",
    "docs/entrega/04_Cierre_simulacion_sin_robot.md",
    "docs/usuario/25_Reencuadre_formal_TFG_HRI.md",
    "docs/usuario/22_Asistente_proactivo_y_grafo_HRI.md",
    "docs/usuario/32_Evaluacion_usuarios_no_expertos.md",
    "config/hri/project_phase_matrix.json",
    "config/hri/non_expert_user_study_protocol.json",
    "config/lab/go2_real_adapter_contract.json",
    "config/lab/go2_physical_stop_protocol.json",
    "scripts/README.md",
    "scripts/validate_hri_offline_release.sh",
    "scripts/go2_lab_day.sh",
    "scripts/audit_hri_project_phases.sh",
    "scripts/audit_repository_structure.sh",
    "scripts/analyze_hri_user_study_results.sh",
    "docs/governance/09_script_catalog_and_layout.md",
]
CONTENT_CONTRACTS = {
    "docs/entrega/00_Indice_memoria_TFG_HRI.md": [
        "No se delega el control del robot a un LLM",
    ],
    "docs/entrega/01_Contribuciones_y_evidencias.md": [
        "physical_motion_allowed=false",
    ],
    "docs/entrega/02_Guia_exposicion_tecnica.md": ["Limitaciones honestas"],
    "docs/entrega/03_Diagramas_arquitectura_HRI.md": [
        "LLM opcional",
        "SafetySupervisor",
        "physical_motion_allowed=false",
    ],
    "docs/entrega/04_Cierre_simulacion_sin_robot.md": [
        "simulacion sin robot real",
        "var/simulation_release/latest.json",
        "validate_pre_lab_release_gate.sh",
        "DEFERRED_TO_SUPERVISED_LAB",
    ],
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def git(root: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(root), *args],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return completed.stdout.strip() if completed.returncode == 0 else ""


def atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, ensure_ascii=True) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


root = Path(sys.argv[1]).resolve()
output = Path(sys.argv[2]).expanduser()
if not output.is_absolute():
    output = (root / output).resolve()
maximum_age = int(sys.argv[3])
started = utc_now()
run_dir = output.parent / f"run_{started.strftime('%Y%m%d-%H%M%S-%f')}"
logs_dir = run_dir / "logs"
logs_dir.mkdir(parents=True, exist_ok=False)
results: list[dict[str, Any]] = []


def result(name: str, passed: bool, detail: str, **extra: Any) -> None:
    results.append(
        {"name": name, "status": "PASS" if passed else "FAIL", "detail": detail, **extra}
    )


commit = git(root, "rev-parse", "HEAD")
branch = git(root, "branch", "--show-current")
result(
    "git_commit",
    bool(re.fullmatch(r"[0-9a-f]{40}", commit)),
    commit or "Git HEAD unavailable",
)

missing = [name for name in REQUIRED_FILES if not (root / name).is_file() or not (root / name).stat().st_size]
result(
    "required_files",
    not missing,
    "all required delivery artifacts are non-empty" if not missing else "missing or empty artifacts",
    missing=missing,
)

content_errors: list[str] = []
for relative, anchors in CONTENT_CONTRACTS.items():
    path = root / relative
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    content_errors.extend(
        f"{relative}: missing {anchor!r}" for anchor in anchors if anchor not in text
    )
    if relative.endswith("04_Cierre_simulacion_sin_robot.md") and re.search(
        r"/20[0-9]{6}-[0-9]{6}", text
    ):
        content_errors.append(
            f"{relative}: timestamped var evidence must not be presented as current"
        )
result(
    "document_contracts",
    not content_errors,
    "delivery claims use canonical current evidence" if not content_errors else "document contract mismatch",
    errors=content_errors,
)

commands = [
    ("hri_phase_reference_audit", [str(root / "scripts/audit_hri_project_phases.sh")]),
    ("hri_user_study_protocol_audit", [str(root / "scripts/audit_hri_user_study_protocol.sh")]),
    ("repository_structure_audit", [str(root / "scripts/audit_repository_structure.sh")]),
]
for name, command in commands:
    log_path = logs_dir / f"{name}.log"
    completed = subprocess.run(
        command,
        cwd=root,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    log_path.write_text(completed.stdout, encoding="utf-8")
    result(
        name,
        completed.returncode == 0,
        "audit command passed" if completed.returncode == 0 else f"audit command exited {completed.returncode}",
        log=str(log_path),
        returncode=completed.returncode,
    )

phase_path = root / "var/reports/hri_phase_audit/latest.json"
phase_contract_ok = False
phase_contract_error = "phase audit report missing"
if phase_path.is_file():
    try:
        phase = json.loads(phase_path.read_text(encoding="utf-8"))
        phase_contract_ok = bool(
            isinstance(phase, dict)
            and phase.get("version") == "2026.07.hri-project-phase-audit-v3"
            and phase.get("ready") is True
            and phase.get("readiness_scope") == "matrix_and_reference_contract_only"
            and phase.get("script_execution_claimed") is False
            and phase.get("phase_completion_evidence_complete") is False
        )
        phase_contract_error = (
            "phase audit truthfully limits itself to reference resolution"
            if phase_contract_ok
            else "phase audit overclaims or has the wrong schema"
        )
    except (OSError, json.JSONDecodeError) as exc:
        phase_contract_error = f"invalid phase audit report: {exc}"
result("phase_audit_semantics", phase_contract_ok, phase_contract_error)

final_commit = git(root, "rev-parse", "HEAD")
worktree_status = git(root, "status", "--porcelain", "--untracked-files=normal")
git_stable = bool(commit and final_commit == commit and not worktree_status)
result(
    "git_state_final",
    git_stable,
    "HEAD unchanged and tracked worktree clean" if git_stable else "HEAD changed or tracked worktree is dirty",
    initial_commit=commit,
    final_commit=final_commit,
    worktree_status=worktree_status.splitlines(),
)

finished = utc_now()
age = max(0, int((utc_now() - finished).total_seconds()))
all_pass = all(item["status"] == "PASS" for item in results)
report = {
    "schema": SCHEMA,
    "status": "PASS" if all_pass else "FAIL",
    "complete": all_pass,
    "scope": SCOPE,
    "started_at": iso(started),
    "recorded_at": iso(finished),
    "git": {
        "branch": branch,
        "commit": commit,
        "final_commit": final_commit,
        "tracked_worktree_clean": not worktree_status,
        "worktree_clean": not worktree_status,
        "untracked_files_checked": True,
    },
    "freshness": {
        "age_seconds": age,
        "max_age_seconds": maximum_age,
        "is_fresh": age <= maximum_age,
    },
    "required_checks": [item["name"] for item in results],
    "required_results": results,
    "safety": {
        "activation_effect": "none",
        "physical_motion_allowed": False,
        "physical_or_presential_gates_required": True,
        "physical_or_presential_gates_satisfied": False,
        "physical_or_presential_gates_required_for_this_scope": False,
        "physical_or_presential_gates_status": "DEFERRED_TO_SUPERVISED_LAB",
    },
    "run_directory": str(run_dir),
}
atomic_write(run_dir / "summary.json", report)
atomic_write(output, report)
if all_pass:
    print(f"[PASS] paquete de entrega final HRI auditado: {output}")
    raise SystemExit(0)
print(f"[FAIL] paquete de entrega final HRI incompleto: {output}", file=sys.stderr)
for item in results:
    if item["status"] != "PASS":
        print(f"[FAIL] {item['name']}: {item['detail']}", file=sys.stderr)
raise SystemExit(1)
PY
