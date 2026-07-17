#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
mode="source"
allow_dirty="false"
full="false"
include_simulation_smoke="false"
step_timeout="${TFG_MIGRATION_STEP_TIMEOUT:-600}"
output_dir=""

usage() {
  cat <<EOF
Uso:
  ./scripts/validate_migration_readiness.sh [opciones]

Opciones:
  --source-host              Valida el host actual antes de commitear/pushear. Default.
  --target-host              Valida el portatil nuevo como host canonico.
  --allow-dirty              No falla si el repo tiene cambios locales; lo marca WARN.
  --quick                    Modo corto explicito (default): omite gates largos.
  --full                     Ejecuta gates largos: pytest completo, release offline, inventario y smoke lab_discovery.
  --include-simulation-smoke Ejecuta solo el smoke lab_discovery adicional.
  --step-timeout SEGUNDOS    Timeout por paso. Default: $step_timeout.
  --output DIR               Directorio de evidencia. Default var/migration/readiness/<timestamp>.

Checks siempre incluidos:
  - manifiesto de migracion;
  - bundle publico de handoff/migracion y verificacion de integridad;
  - docs, auditoria publica y sintaxis de scripts.

Contratos:
  - No instala dependencias.
  - No publica movimiento real.
  - No toca GRUB ni drivers.
  - En target-host exige doctor acelerado PASS para RTX/GPU suficiente.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --source-host)
      mode="source"
      shift
      ;;
    --target-host)
      mode="target"
      shift
      ;;
    --allow-dirty)
      allow_dirty="true"
      shift
      ;;
    --quick)
      full="false"
      include_simulation_smoke="false"
      shift
      ;;
    --full)
      full="true"
      include_simulation_smoke="true"
      shift
      ;;
    --include-simulation-smoke)
      include_simulation_smoke="true"
      shift
      ;;
    --step-timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --step-timeout" >&2; exit 2; }
      step_timeout="$2"
      shift 2
      ;;
    --output)
      [[ $# -ge 2 ]] || { echo "Falta valor para --output" >&2; exit 2; }
      output_dir="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Opcion no soportada: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

case "$mode" in
  source|target) ;;
  *) echo "Modo no soportado: $mode" >&2; exit 2 ;;
esac

if [[ -z "$output_dir" ]]; then
  output_dir="$repo_root/var/migration/readiness/$(date '+%Y%m%d-%H%M%S')-$mode"
fi
mkdir -p "$output_dir/logs"
summary_json="$output_dir/summary.json"
summary_md="$output_dir/summary.md"
records_file="$output_dir/.records.json"
printf '[]' >"$records_file"

overall="PASS"

record_check() {
  local name="$1"
  local status="$2"
  local detail="$3"
  local log_path="${4:-}"
  python3 - <<'PY' "$records_file" "$name" "$status" "$detail" "$log_path"
import json
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
records = json.loads(path.read_text(encoding="utf-8"))
records.append({"name": sys.argv[2], "status": sys.argv[3], "detail": sys.argv[4], "log": sys.argv[5]})
path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
PY
  case "$status" in
    FAIL) overall="FAIL" ;;
    WARN) [[ "$overall" == "PASS" ]] && overall="WARN" ;;
  esac
  printf '[%s] %s: %s\n' "$status" "$name" "$detail"
}

run_step() {
  local name="$1"
  shift
  local log_file="$output_dir/logs/${name}.log"
  printf '\n[%s] INICIO %s\n' "$(date '+%H:%M:%S')" "$name" | tee -a "$log_file"
  set +e
  timeout --foreground "$step_timeout" "$@" >>"$log_file" 2>&1
  local rc=$?
  set -e
  if [[ "$rc" -eq 0 ]]; then
    record_check "$name" "PASS" "OK" "$log_file"
  elif [[ "$rc" -eq 124 ]]; then
    record_check "$name" "FAIL" "Timeout ${step_timeout}s" "$log_file"
  else
    record_check "$name" "FAIL" "Exit code $rc" "$log_file"
  fi
}

run_warn_step() {
  local name="$1"
  shift
  local log_file="$output_dir/logs/${name}.log"
  set +e
  timeout --foreground "$step_timeout" "$@" >"$log_file" 2>&1
  local rc=$?
  set -e
  if [[ "$rc" -eq 0 ]]; then
    record_check "$name" "PASS" "OK" "$log_file"
  elif [[ "$rc" -eq 124 ]]; then
    record_check "$name" "WARN" "Timeout ${step_timeout}s" "$log_file"
  else
    record_check "$name" "WARN" "Exit code $rc" "$log_file"
  fi
}

cd "$repo_root"

printf '# TFG migration readiness\n' >"$summary_md"
printf '\n- mode: `%s`\n- evidence: `%s`\n- full: `%s`\n- include_simulation_smoke: `%s`\n\n' \
  "$mode" "$output_dir" "$full" "$include_simulation_smoke" >>"$summary_md"

if [[ -f /etc/os-release ]]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  if [[ "${ID:-}" == "ubuntu" && "${VERSION_ID:-}" == "22.04" ]]; then
    record_check "ubuntu_22_04" "PASS" "${PRETTY_NAME:-Ubuntu}"
  else
    record_check "ubuntu_22_04" "FAIL" "Se esperaba Ubuntu 22.04; detectado ${PRETTY_NAME:-desconocido}"
  fi
else
  record_check "ubuntu_22_04" "FAIL" "No existe /etc/os-release"
fi

if grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null; then
  record_check "native_host" "FAIL" "WSL detectado"
else
  record_check "native_host" "PASS" "Ubuntu nativo"
fi

branch="$(git branch --show-current 2>/dev/null || true)"
head="$(git rev-parse --short HEAD 2>/dev/null || true)"
remote="$(git remote get-url origin 2>/dev/null || true)"
record_check "git_identity" "PASS" "branch=${branch:-unknown} head=${head:-unknown} remote=${remote:-none}"

changed_count="$(git status --short | wc -l | tr -d ' ')"
if [[ "$changed_count" == "0" ]]; then
  record_check "git_clean" "PASS" "worktree limpio"
elif [[ "$allow_dirty" == "true" ]]; then
  git status --short >"$output_dir/git_status_short.txt"
  record_check "git_clean" "WARN" "worktree sucio: $changed_count entradas; permitido por --allow-dirty" "$output_dir/git_status_short.txt"
else
  git status --short >"$output_dir/git_status_short.txt"
  record_check "git_clean" "FAIL" "worktree sucio: $changed_count entradas; commit/push antes de migrar" "$output_dir/git_status_short.txt"
fi

if git check-ignore -q privado/00_NUEVO_AGENTE_START_HERE_2026-06-26.md \
  && git check-ignore -q .env \
  && git check-ignore -q var/migration/readiness/example.json; then
  record_check "ignore_policy" "PASS" "privado, .env y var/migration ignorados"
else
  record_check "ignore_policy" "FAIL" "politica .gitignore incompleta"
fi

run_step "migration_manifest" ./scripts/export_ubuntu_migration_manifest.sh --no-status --output "$output_dir/migration_manifest.json"
python3 -m json.tool "$output_dir/migration_manifest.json" >/dev/null
run_step "migration_handoff_bundle" ./scripts/export_migration_handoff_bundle.sh --output "$output_dir/handoff_bundle"
run_step "migration_handoff_bundle_verify" ./scripts/verify_migration_handoff_bundle.sh --latest "$output_dir/handoff_bundle"

if [[ "$mode" == "target" ]]; then
  run_step "accelerated_host" ./scripts/doctor_ubuntu_accelerated_host.sh
else
  run_warn_step "accelerated_host_source_probe" ./scripts/doctor_ubuntu_accelerated_host.sh
fi

run_step "audit_docs_links" ./scripts/audit_docs_links.sh
run_step "audit_public_repo" ./scripts/audit_public_repo.sh
run_step "audit_script_syntax" ./scripts/audit_script_syntax.sh

if [[ "$full" == "true" ]]; then
  run_step "pytest_full" .venv/bin/python -m pytest -q --maxfail=1 --durations=25
  run_step "validate_hri_offline_release" ./scripts/validate_hri_offline_release.sh
  run_step "perception_inventory_hardware" ./scripts/audit_perception_inventory_contract.sh \
    --generate-lab-discovery --seed 42 --min-objects 8 --max-objects 8 --mode hardware
fi

if [[ "$include_simulation_smoke" == "true" ]]; then
  run_step "smoke_lab_discovery_hri" ./scripts/smoke_lab_discovery_hri.sh
fi

python3 - <<'PY' "$records_file" "$summary_json" "$summary_md" "$overall" "$mode" "$output_dir"
import json
import pathlib
import sys

records = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
payload = {
    "schema": "tfg.migration_readiness.v1",
    "overall_status": sys.argv[4],
    "mode": sys.argv[5],
    "evidence_dir": sys.argv[6],
    "checks": records,
}
pathlib.Path(sys.argv[2]).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
with pathlib.Path(sys.argv[3]).open("a", encoding="utf-8") as f:
    f.write("## Resultado\n\n")
    f.write(f"Overall: **{payload['overall_status']}**\n\n")
    for item in records:
        log = f" (`{item['log']}`)" if item.get("log") else ""
        f.write(f"- [{item['status']}] `{item['name']}`: {item['detail']}{log}\n")
PY

rm -f "$records_file"
printf '\nResultado: %s\nEvidencia: %s\n' "$overall" "$output_dir"
case "$overall" in
  PASS) exit 0 ;;
  WARN) exit 2 ;;
  *) exit 1 ;;
esac
