#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
summary_dir="$repo_root/var/host_audit/latest"
summary_json="$summary_dir/doctor_bootstrap_ready_summary.json"
summary_txt="$summary_dir/doctor_bootstrap_ready_summary.txt"
bundle_latest="$repo_root/var/diagnostics/bundles/latest.zip"
checks_file="$(mktemp)"

base_url="http://127.0.0.1:8000"
with_mock="0"
profile="auto"

cleanup() {
  rm -f "$checks_file"
}
trap cleanup EXIT

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"
prepare_log_dir "$repo_root/var/bootstrap_logs"

skip() {
  printf '%s[SKIP]%s %s\n' "$BOOTSTRAP_BLUE" "$BOOTSTRAP_RESET" "$*"
}

usage() {
  cat <<EOF
Uso:
  ./scripts/doctor_bootstrap_ready.sh [--base-url URL] [--with-mock] [--profile auto|native|wsl]

Opciones:
  --base-url URL   URL base del Voice Gateway. Default: http://127.0.0.1:8000
  --with-mock      Ejecuta tambien ./scripts/validate_mock_campaigns.sh
  --profile VALUE  Fuerza el perfil: auto, native o wsl. Default: auto
EOF
}

append_check() {
  local name="$1"
  local status="$2"
  local detail="$3"
  local artifact_path="${4:-}"
  python3 - <<'PY' "$checks_file" "$name" "$status" "$detail" "$artifact_path"
from __future__ import annotations

import json
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
records = json.loads(path.read_text(encoding="utf-8")) if path.exists() and path.stat().st_size else []
records.append(
    {
        "name": sys.argv[2],
        "status": sys.argv[3],
        "detail": sys.argv[4],
        "artifact_path": sys.argv[5],
    }
)
path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
PY
}

print_status_line() {
  local status="$1"
  local message="$2"
  case "$status" in
    PASS) pass "$message" ;;
    WARN) warn "$message" ;;
    FAIL) fail "$message" ;;
    SKIP) skip "$message" ;;
    *) printf '%s[%s]%s %s\n' "$BOOTSTRAP_DIM" "$status" "$BOOTSTRAP_RESET" "$message" ;;
  esac
}

record_json_summary() {
  local check_name="$1"
  local json_path="$2"
  if [[ ! -f "$json_path" ]]; then
    append_check "$check_name" "FAIL" "No se ha generado $json_path" "$json_path"
    print_status_line "FAIL" "$check_name -> falta $(realpath --relative-to="$repo_root" "$json_path" 2>/dev/null || printf '%s' "$json_path")"
    return
  fi

  local parsed
  parsed="$(python3 - <<'PY' "$json_path"
from __future__ import annotations

import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
payload = json.loads(path.read_text(encoding="utf-8"))
checks = payload.get("checks", [])
warns = sum(1 for item in checks if item.get("status") == "WARN")
fails = sum(1 for item in checks if item.get("status") == "FAIL")
passes = sum(1 for item in checks if item.get("status") == "PASS")
profile = payload.get("profile", "report")
status = payload.get("overall_status", "WARN")
detail = f"profile={profile} pass={passes} warn={warns} fail={fails}"
print(status)
print(detail)
PY
)"
  local status detail
  status="$(printf '%s\n' "$parsed" | sed -n '1p')"
  detail="$(printf '%s\n' "$parsed" | sed -n '2p')"
  append_check "$check_name" "$status" "$detail" "$json_path"
  print_status_line "$status" "$check_name -> $detail"
}

record_bundle_status() {
  local check_name="$1"
  local zip_path="$2"
  if [[ -f "$zip_path" ]]; then
    append_check "$check_name" "PASS" "bundle=$(realpath --relative-to="$repo_root" "$zip_path" 2>/dev/null || printf '%s' "$zip_path")" "$zip_path"
    print_status_line "PASS" "$check_name -> $(realpath --relative-to="$repo_root" "$zip_path" 2>/dev/null || printf '%s' "$zip_path")"
  else
    append_check "$check_name" "FAIL" "No existe $zip_path" "$zip_path"
    print_status_line "FAIL" "$check_name -> falta latest.zip"
  fi
}

run_doctor_script() {
  local step_name="$1"
  local artifact_name="$2"
  shift 2
  if ! run_step "$step_name" "$@"; then
    :
  fi
  record_json_summary "$step_name" "$summary_dir/$artifact_name"
}

detect_profile() {
  if [[ "$profile" == "wsl" ]]; then
    printf 'wsl'
    return
  fi
  if [[ "$profile" == "native" ]]; then
    printf 'native'
    return
  fi
  if grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null; then
    printf 'wsl'
  else
    printf 'native'
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --base-url)
      [[ $# -ge 2 ]] || { echo "Falta valor para --base-url" >&2; exit 1; }
      base_url="$2"
      shift 2
      ;;
    --with-mock)
      with_mock="1"
      shift
      ;;
    --profile)
      [[ $# -ge 2 ]] || { echo "Falta valor para --profile" >&2; exit 1; }
      profile="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Opcion no soportada: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

mkdir -p "$summary_dir"

effective_profile="$(detect_profile)"

phase "Doctor unificado del bootstrap"
printf 'Repo: %s\n' "$repo_root"
printf 'Perfil detectado: %s\n' "$effective_profile"
printf 'Base URL: %s\n' "$base_url"

if [[ -d "$repo_root/.git" ]]; then
  append_check "repo_root" "PASS" "$repo_root" "$repo_root"
  pass "repo_root -> $repo_root"
else
  append_check "repo_root" "FAIL" "No existe .git en $repo_root" "$repo_root"
  fail "repo_root -> falta .git en $repo_root"
fi

if [[ -x "$repo_root/.venv/bin/python" ]]; then
  append_check "python_venv" "PASS" "$repo_root/.venv/bin/python" "$repo_root/.venv/bin/python"
  pass "python_venv -> .venv listo"
else
  append_check "python_venv" "FAIL" "No existe $repo_root/.venv/bin/python" "$repo_root/.venv/bin/python"
  fail "python_venv -> falta .venv"
fi

if gh auth status >/dev/null 2>&1; then
  append_check "gh_auth" "PASS" "gh auth status correcto"
  pass "gh_auth -> sesion activa"
else
  append_check "gh_auth" "WARN" "gh no esta autenticado"
  warn "gh_auth -> sesion ausente"
fi

common_peer="$HOME/TFG/TFG"
private_peer="$HOME/TFG/LOCAL/LOCALTFG"
if [[ -d "$common_peer/.git" ]]; then
  append_check "peer_repo_tfg" "PASS" "$common_peer" "$common_peer"
  pass "peer_repo_tfg -> presente"
else
  append_check "peer_repo_tfg" "WARN" "No existe $common_peer" "$common_peer"
  warn "peer_repo_tfg -> no encontrado"
fi

if [[ -d "$private_peer/.git" ]]; then
  append_check "peer_repo_localtfg" "PASS" "$private_peer" "$private_peer"
  pass "peer_repo_localtfg -> presente"
else
  append_check "peer_repo_localtfg" "WARN" "No existe $private_peer" "$private_peer"
  warn "peer_repo_localtfg -> no encontrado"
fi

if [[ "$effective_profile" == "native" ]]; then
  run_doctor_script "doctor_ssh_access" "ssh_access_summary.json" bash "$repo_root/scripts/doctor_ssh_access.sh"
else
  append_check "doctor_ssh_access" "SKIP" "No aplica en WSL"
  skip "doctor_ssh_access -> no aplica en WSL"
fi

run_doctor_script "doctor_ubuntu_host" "summary.json" bash "$repo_root/scripts/doctor_ubuntu_host.sh" "$base_url"

if [[ "$effective_profile" == "wsl" ]]; then
  run_doctor_script "doctor_wsl_graphics" "wsl_graphics_summary.json" bash "$repo_root/scripts/doctor_wsl_graphics.sh"
else
  append_check "doctor_wsl_graphics" "SKIP" "No aplica en Ubuntu nativo"
  skip "doctor_wsl_graphics -> no aplica en Ubuntu nativo"
fi

run_doctor_script "doctor_ros_graphics" "ros_graphics_summary.json" bash "$repo_root/scripts/doctor_ros_graphics.sh"

if [[ "$with_mock" == "1" ]]; then
  if ! run_step "validate_mock_campaigns" bash "$repo_root/scripts/validate_mock_campaigns.sh"; then
    append_check "validate_mock_campaigns" "FAIL" "Fallo validate_mock_campaigns"
    fail "validate_mock_campaigns -> fallo"
  else
    append_check "validate_mock_campaigns" "PASS" "Campanas mock completadas"
    pass "validate_mock_campaigns -> ok"
  fi
else
  append_check "validate_mock_campaigns" "SKIP" "Usa --with-mock para incluir campanas mock"
  skip "validate_mock_campaigns -> omitido; usa --with-mock"
fi

if ! run_step "collect_ubuntu_audit_bundle" bash "$repo_root/scripts/collect_ubuntu_audit_bundle.sh" "$base_url"; then
  append_check "collect_ubuntu_audit_bundle" "FAIL" "No se pudo generar el bundle" "$bundle_latest"
  fail "collect_ubuntu_audit_bundle -> fallo"
else
  record_bundle_status "collect_ubuntu_audit_bundle" "$bundle_latest"
fi

python3 - <<'PY' "$checks_file" "$summary_json" "$summary_txt" "$effective_profile" "$base_url"
from __future__ import annotations

import json
import sys
from pathlib import Path

checks = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")) if Path(sys.argv[1]).exists() else []
overall = "PASS"
if any(item.get("status") == "FAIL" for item in checks):
    overall = "FAIL"
elif any(item.get("status") == "WARN" for item in checks):
    overall = "WARN"

payload = {
    "overall_status": overall,
    "profile": sys.argv[4],
    "base_url": sys.argv[5],
    "checks": checks,
}
Path(sys.argv[2]).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
lines = [f"[{item['status']}] {item['name']}: {item['detail']}" for item in checks]
Path(sys.argv[3]).write_text("\n".join(lines) + "\n", encoding="utf-8")
print(overall)
PY

overall_status="$(python3 - <<'PY' "$summary_json"
from __future__ import annotations

import json
import sys
from pathlib import Path

payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
print(payload["overall_status"])
PY
)"

phase "Resumen final"
printf 'Resumen TXT : %s\n' "$summary_txt"
printf 'Resumen JSON: %s\n' "$summary_json"

case "$overall_status" in
  PASS)
    pass "doctor_bootstrap_ready -> PASS"
    exit 0
    ;;
  WARN)
    warn "doctor_bootstrap_ready -> WARN"
    exit 2
    ;;
  *)
    fail "doctor_bootstrap_ready -> FAIL"
    exit 1
    ;;
esac
