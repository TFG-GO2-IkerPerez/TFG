#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
contract_path="$repo_root/config/lab/go2_real_adapter_contract.json"
physical_completion_calibration="${TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH:-}"
physical_completion_evidence_manifest="${TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH:-}"

go2_lab_env="${TFG_ROS_LAB_ENV:-$HOME/.config/tfg/ros_lab.env}"
if [[ -f "$go2_lab_env" ]]; then
  # shellcheck disable=SC1090
  source "$go2_lab_env"
fi

interface="${TFG_GO2_INTERFACE:-enp2s0}"
timeout_seconds="${TFG_GO2_STATIC_TIMEOUT:-6}"
domain_id="${ROS_DOMAIN_ID:-0}"
run_preflight="no"
open_ufw="no"
run_probe="yes"
run_ping="yes"
require_pass="no"
bridge_preflight="no"
gate_report="${TFG_GO2_GATE_REPORT_PATH:-}"
target_mode="${TFG_TARGET_MODE:-}"
configure_requested="no"
no_preflight_requested="no"
open_ufw_requested="no"
no_open_ufw_requested="no"
no_ping_requested="no"
no_probe_requested="no"
strict_disabled_actions="no"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

usage() {
  cat <<EOF
Uso:
  ./scripts/go2_lab_static_readiness.sh [opciones]

Opciones:
  --interface IFACE      Interfaz Ethernet conectada al Go2. Default: $interface
  --timeout SEGUNDOS     Timeout corto para consultas ROS2. Default: $timeout_seconds
  --domain ID            ROS_DOMAIN_ID del Go2. Default: $domain_id
  --configure            Configura IP/DDS mediante preflight antes de auditar.
  --open-ufw             Con --configure, solicita reglas UFW de laboratorio.
  --no-preflight         Alias compatible del modo audit-only por defecto.
  --no-open-ufw          No solicita reglas UFW multicast/unicast (default).
  --no-ping              No comprueba IPs conocidas del Go2.
  --no-probe             No ejecuta probe_go2_observability.sh.
  --require-pass         Devuelve error si el resultado contiene WARN.
  --bridge-preflight     Solo valida configuracion SDK2 local; no carga ROS ni abre red.
  --gate-report PATH     Informe v2 para --bridge-preflight.
  --target-mode PROFILE  MICRO, MAPPED o FULL para --bridge-preflight.
  --physical-completion-calibration PATH
                        Calibracion privada firmada de odometria/completion para
                        SDK2 no-StopMove; tambien TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH.
  --physical-completion-evidence-manifest PATH
                        Manifiesto privado que rehashea la evidencia fisica; tambien
                        TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH.

Garantia:
  Por defecto es audit-only y no modifica la red del host. --configure habilita
  el preflight de red de forma explicita. Nunca publica movimiento ni toca el Go2.
  --bridge-preflight solo lee y verifica archivos locales antes de delegar al
  preflight SDK2; no carga ROS, no inicializa SDK2 ni abre red.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --interface)
      interface="${2:?Falta interfaz}"
      shift 2
      ;;
    --timeout)
      timeout_seconds="${2:?Falta timeout}"
      shift 2
      ;;
    --domain)
      domain_id="${2:?Falta dominio}"
      shift 2
      ;;
    --configure)
      run_preflight="yes"
      configure_requested="yes"
      shift
      ;;
    --open-ufw)
      open_ufw="yes"
      open_ufw_requested="yes"
      shift
      ;;
    --no-preflight)
      run_preflight="no"
      no_preflight_requested="yes"
      shift
      ;;
    --no-open-ufw)
      open_ufw="no"
      no_open_ufw_requested="yes"
      shift
      ;;
    --no-ping)
      run_ping="no"
      no_ping_requested="yes"
      shift
      ;;
    --no-probe)
      run_probe="no"
      no_probe_requested="yes"
      shift
      ;;
    --require-pass)
      require_pass="yes"
      shift
      ;;
    --bridge-preflight)
      bridge_preflight="yes"
      shift
      ;;
    --gate-report)
      gate_report="${2:?Falta gate report}"
      shift 2
      ;;
    --target-mode)
      target_mode="${2:?Falta perfil actuante}"
      shift 2
      ;;
    --physical-completion-calibration)
      physical_completion_calibration="${2:?Falta calibracion de completion fisica}"
      shift 2
      ;;
    --physical-completion-evidence-manifest)
      physical_completion_evidence_manifest="${2:?Falta manifiesto de evidencia fisica}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Argumento no reconocido: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ "$configure_requested" == "yes" && "$no_preflight_requested" == "yes" ]]; then
  echo "[FAIL] --configure y --no-preflight son incompatibles, independientemente del orden." >&2
  exit 2
fi
if [[ "$open_ufw_requested" == "yes" && "$no_open_ufw_requested" == "yes" ]]; then
  echo "[FAIL] --open-ufw y --no-open-ufw son incompatibles, independientemente del orden." >&2
  exit 2
fi
if [[ "$no_preflight_requested" == "yes" && "$no_ping_requested" == "yes" && "$no_probe_requested" == "yes" ]]; then
  strict_disabled_actions="yes"
fi

if [[ ! "$domain_id" =~ ^[0-9]{1,3}$ ]] || ((10#$domain_id > 232)); then
  echo "ROS_DOMAIN_ID debe ser un entero entre 0 y 232: $domain_id" >&2
  exit 2
fi
domain_id="$((10#$domain_id))"

if [[ "$open_ufw" == "yes" && "$run_preflight" != "yes" ]]; then
  echo "[FAIL] --open-ufw exige --configure." >&2
  exit 2
fi

is_explicitly_false() {
  local value="${1,,}"
  [[ -z "$value" || "$value" == "0" || "$value" == "false" || "$value" == "no" || "$value" == "off" ]]
}

validate_non_actuating_environment() {
  local variable_name=""
  local variable_value=""
  local -a real_enable_variables=()

  mapfile -t real_enable_variables < <(
    compgen -v | LC_ALL=C sort -u | grep -E '^TFG_GO2_REAL_[A-Z0-9_]*ENABLE$' || true
  )
  for variable_name in "${real_enable_variables[@]}"; do
    variable_value="${!variable_name-}"
    if ! is_explicitly_false "$variable_value"; then
      printf '[FAIL] Readiness no actuante exige %s=0/false/off; recibido %q.\n' \
        "$variable_name" "$variable_value" >&2
      return 1
    fi
  done

  for variable_name in TFG_GO2_ALLOW_SUPERVISED_PUBLISH TFG_GO2_BRIDGE_ARMED; do
    variable_value="${!variable_name-}"
    if ! is_explicitly_false "$variable_value"; then
      printf '[FAIL] Readiness no actuante exige %s=0/false/off; recibido %q.\n' \
        "$variable_name" "$variable_value" >&2
      return 1
    fi
  done

  if [[ -n "${TFG_GO2_COMMAND_TRANSPORT:-}" && "${TFG_GO2_COMMAND_TRANSPORT}" != "audit_log" ]]; then
    printf '[FAIL] Readiness no actuante solo admite TFG_GO2_COMMAND_TRANSPORT=audit_log; recibido %q.\n' \
      "$TFG_GO2_COMMAND_TRANSPORT" >&2
    return 1
  fi
  case "${target_mode^^}" in
    HARDWARE_MICRO_LAB|HARDWARE_MAPPED_LAB|HARDWARE_ARM_LAB|HARDWARE_FULL_LAB)
      printf '[FAIL] Readiness no actuante no admite el perfil actuante %q.\n' "$target_mode" >&2
      return 1
      ;;
  esac
}

if [[ "$bridge_preflight" != "yes" ]]; then
  validate_non_actuating_environment || exit 2
fi

if [[ "$bridge_preflight" == "yes" ]]; then
  if [[ "$run_preflight" == "yes" || "$open_ufw" == "yes" ]]; then
    echo "[FAIL] --bridge-preflight no admite --configure ni --open-ufw." >&2
    exit 2
  fi
  if [[ -z "$target_mode" ]]; then
    echo "[FAIL] --bridge-preflight exige --target-mode actuante." >&2
    exit 2
  fi
  if [[ -z "$gate_report" ]]; then
    echo "[FAIL] --bridge-preflight exige --gate-report v2." >&2
    exit 2
  fi
  if [[ -z "$physical_completion_calibration" ]]; then
    echo "[FAIL] SDK2 no-StopMove exige una calibracion privada aprobada de odometria/completion." >&2
    echo "[INFO] Exporta TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH=/ruta/privada/calibration.json" >&2
    echo "[INFO] La plantilla versionada no es aprobable: config/lab/go2_physical_completion_calibration.template.json" >&2
    exit 2
  fi
  if [[ "$(realpath -m -- "$physical_completion_calibration")" == \
    "$repo_root/config/lab/go2_physical_completion_calibration.template.json" ]]; then
    echo "[FAIL] template debe ser false; la plantilla versionada no puede autorizar SDK2." >&2
    echo "[FAIL] approved debe ser true tras la calibracion fisica supervisada." >&2
    echo "[INFO] Este gate solo leyo archivos locales; ROS, SDK2, red y movimiento siguen sin iniciar." >&2
    exit 2
  fi
  if [[ -z "${TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_KEY_FILE:-}" ]]; then
    echo "[FAIL] Falta TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_KEY_FILE para verificar la firma HMAC." >&2
    echo "[INFO] Usa un archivo privado 0400/0600 de al menos 32 bytes; no pongas la clave en variables ni en el repo." >&2
    exit 2
  fi
  if [[ -z "$physical_completion_evidence_manifest" ]]; then
    echo "[FAIL] Falta el manifiesto privado de evidencia fisica verificable." >&2
    echo "[INFO] Exporta TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH=/ruta/privada/evidence-manifest.json" >&2
    exit 2
  fi
  export TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH="$physical_completion_calibration"
  export TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH="$physical_completion_evidence_manifest"
  export PYTHONPATH="$repo_root/ros2_ws/src/bridges/go2_bridge:${PYTHONPATH:-}"
  "$python_bin" - "$physical_completion_calibration" "$target_mode" <<'PY'
from pathlib import Path
import sys

from go2_bridge.command_bridge import ACTUATING_TARGET_PROFILES
from go2_bridge.physical_completion import load_physical_completion_policy

calibration_path = Path(sys.argv[1])
target_mode = sys.argv[2]
expected_profile = ACTUATING_TARGET_PROFILES.get(target_mode)
if expected_profile is None:
    raise SystemExit(f"[FAIL] Perfil actuante desconocido: {target_mode}")
try:
    policy = load_physical_completion_policy(
        calibration_path,
        expected_profile=expected_profile,
    )
except (OSError, TypeError, ValueError) as exc:
    raise SystemExit(
        "[FAIL] Calibracion de odometria/completion no apta para SDK2 "
        f"no-StopMove: {exc}\n"
        "[INFO] Este gate solo leyo archivos locales; ROS, SDK2, red y "
        "movimiento siguen sin iniciar."
    ) from exc
print(
    "[PASS] Calibracion firmada y evidencia rehasheada de odometria/completion "
    f"aprobadas para {target_mode}: id={policy.calibration_id} "
    "(solo verificacion local)"
)
PY
  exec env TFG_TARGET_MODE="$target_mode" \
    "$repo_root/scripts/run_go2_command_bridge.sh" \
    --preflight-only --sdk2 --armed \
    --interface "$interface" --domain "$domain_id" --gate-report "$gate_report"
fi

timestamp="$(date -u '+%Y%m%d-%H%M%S')"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
git_commit_current="$(git -C "$repo_root" rev-parse HEAD 2>/dev/null || true)"
git_branch_current="$(git -C "$repo_root" branch --show-current 2>/dev/null || true)"
evidence_root="$repo_root/var/go2_lab_safe"
mkdir -p "$evidence_root"
log_dir="$(mktemp -d "$evidence_root/static_readiness_${timestamp}_XXXXXX")"
latest_file="$repo_root/var/go2_lab_safe/static_readiness_latest.txt"
printf '%s\n' "$log_dir" >"$latest_file"

pass_count=0
warn_count=0
fail_count=0
info_count=0
contract_status="MISSING"
cyclonedds_status="MISSING"
ros_network_status="MISSING"
interface_status="MISSING"
ros_graph_status="MISSING"
no_motion_status="PASS"
real_flags_status="PASS"
managed_action_state_status="MISSING"
scan_first_perception_status="MISSING"
termination_signal=""
finalized="false"

phase() {
  printf '\n[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

pass() {
  pass_count=$((pass_count + 1))
  printf '[PASS] %s\n' "$*"
}

warn() {
  warn_count=$((warn_count + 1))
  printf '[WARN] %s\n' "$*"
}

info() {
  info_count=$((info_count + 1))
  printf '[INFO] %s\n' "$*"
}

fail_soft() {
  fail_count=$((fail_count + 1))
  printf '[FAIL] %s\n' "$*"
}

run_timeout() {
  local output_file="$1"
  shift
  timeout -s INT -k 2 "$timeout_seconds" "$@" >"$output_file" 2>&1
}

topic_exists() {
  local topic="$1"
  grep -Fxq "$topic" "$log_dir/topics.txt"
}

write_report() {
  local status="$1"
  local recorded_at
  recorded_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  cat >"$log_dir/summary.txt" <<EOF
Go2 static readiness
status=$status
interface=$interface
ros_domain_id=$domain_id
rmw=${RMW_IMPLEMENTATION:-unset}
cyclonedds_uri=${CYCLONEDDS_URI:-unset}
ros_localhost_only=${ROS_LOCALHOST_ONLY:-unset}
pass=$pass_count
warn=$warn_count
fail=$fail_count
require_pass=$require_pass
configure=$run_preflight
strict_no_preflight_ping_probe=$strict_disabled_actions
info=$info_count
logs=$log_dir

Notas:
- Script solo lectura: no envia movimiento real.
- Si algun topico falta, no implica fallo del robot; indica que esa capacidad no esta exportada en esta sesion.
- La fase de micro-movimientos reales requiere otro paso de habilitacion y validacion con supervisor.
EOF

  STATUS="$status" \
  TIMESTAMP="$timestamp" \
  STARTED_AT="$started_at" \
  RECORDED_AT="$recorded_at" \
  TERMINATION_SIGNAL="$termination_signal" \
  GIT_COMMIT="$git_commit_current" \
  GIT_BRANCH="$git_branch_current" \
  LOG_DIR="$log_dir" \
  STRICT_DISABLED_ACTIONS="$strict_disabled_actions" \
  RUN_PREFLIGHT="$run_preflight" \
  RUN_PING="$run_ping" \
  RUN_PROBE="$run_probe" \
  REAL_FLAGS_STATUS="$real_flags_status" \
  MANAGED_ACTION_STATE_STATUS="$managed_action_state_status" \
  SCAN_FIRST_PERCEPTION_STATUS="$scan_first_perception_status" \
  "$python_bin" - "$contract_status" "$cyclonedds_status" "$ros_network_status" \
    "$interface_status" "$ros_graph_status" "$no_motion_status" <<'PY'
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path


required = [
    "contract_manifest",
    "cyclonedds",
    "ros_network_scope",
    "interface_present",
    "ros_graph_readonly",
    "no_motion_policy",
]
statuses = dict(zip(required, sys.argv[1:], strict=True))
git_commit = os.environ["GIT_COMMIT"]
git_commit_present = bool(re.fullmatch(r"[0-9a-f]{40}", git_commit))
recorded_at = datetime.fromisoformat(
    os.environ["RECORDED_AT"].replace("Z", "+00:00")
)
age_seconds = max(
    0,
    int((datetime.now(timezone.utc) - recorded_at).total_seconds()),
)
timestamps_fresh = (
    bool(os.environ["STARTED_AT"])
    and bool(os.environ["RECORDED_AT"])
    and age_seconds <= 300
)
required_results = [
    {"name": name, "status": statuses[name]}
    for name in required
]
non_pass = [name for name, value in statuses.items() if value != "PASS"]
integrity_ok = (
    os.environ["STATUS"] == "PASS"
    and not non_pass
    and git_commit_present
    and timestamps_fresh
)
report = {
    "schema": "tfg.go2-static-readiness.v2",
    "status": "PASS" if integrity_ok else os.environ["STATUS"],
    "complete": integrity_ok,
    "timestamp": os.environ["TIMESTAMP"],
    "started_at": os.environ["STARTED_AT"],
    "recorded_at": os.environ["RECORDED_AT"],
    "scope": "go2_read_only_static_readiness_no_motion",
    "git": {"branch": os.environ["GIT_BRANCH"], "commit": git_commit},
    "freshness": {
        "age_seconds": age_seconds,
        "max_age_seconds": 300,
        "is_fresh": timestamps_fresh,
    },
    "required_checks": required,
    "required_results": required_results,
    "checks": required_results,
    "integrity": {
        "required_order_valid": True,
        "missing_checks": [name for name in required if not statuses[name] or statuses[name] == "MISSING"],
        "duplicate_checks": [],
        "unexpected_checks": [],
        "non_pass_checks": non_pass,
        "git_commit_present": git_commit_present,
        "timestamps_fresh": timestamps_fresh,
    },
    "activation_effect": "none",
    "audit_options": {
        "preflight_enabled": os.environ["RUN_PREFLIGHT"] == "yes",
        "ping_enabled": os.environ["RUN_PING"] == "yes",
        "probe_enabled": os.environ["RUN_PROBE"] == "yes",
        "strict_no_preflight_ping_probe": os.environ["STRICT_DISABLED_ACTIONS"] == "yes",
    },
    "local_contracts": {
        "real_flags_fail_closed": os.environ["REAL_FLAGS_STATUS"],
        "managed_signed_action_state_adapter": os.environ["MANAGED_ACTION_STATE_STATUS"],
        "scan_first_perception": os.environ["SCAN_FIRST_PERCEPTION_STATUS"],
    },
    "termination_signal": os.environ.get("TERMINATION_SIGNAL") or None,
}
payload = json.dumps(report, indent=2, ensure_ascii=True) + "\n"
log_dir = Path(os.environ["LOG_DIR"])
temporary = log_dir / ".summary.json.tmp"
temporary.write_text(payload, encoding="utf-8")
temporary.replace(log_dir / "summary.json")
latest = log_dir.parent / "static_readiness_latest.json"
temporary = latest.with_suffix(".tmp")
temporary.write_text(payload, encoding="utf-8")
temporary.replace(latest)
PY
}

handle_termination() {
  local signal_name="$1"
  local exit_code="$2"
  [[ "$finalized" == "true" ]] && exit "$exit_code"
  termination_signal="$signal_name"
  finalized="true"
  write_report "FAIL"
  exit "$exit_code"
}

trap 'handle_termination HUP 129' HUP
trap 'handle_termination INT 130' INT
trap 'handle_termination TERM 143' TERM

phase "Go2 static readiness: comprobaciones sin movimiento"
echo "Repo:      $repo_root"
echo "Interfaz: $interface"
echo "Logs:      $log_dir"
echo "Dominio:   $domain_id"
if [[ "$strict_disabled_actions" == "yes" ]]; then
  info "Modo estricto: preflight, ping y probe quedan deshabilitados sin excepciones."
fi

if [[ "$run_preflight" == "yes" ]]; then
  phase "Preflight Ethernet/DDS"
  preflight_args=(--interface "$interface" --domain "$domain_id" --timeout "$timeout_seconds")
  if [[ "$open_ufw" == "yes" ]]; then
    preflight_args=(--open-ufw "${preflight_args[@]}")
  fi
  if "$repo_root/scripts/preflight_go2_ethernet.sh" "${preflight_args[@]}" >"$log_dir/preflight.log" 2>&1; then
    pass "preflight_go2_ethernet completado."
  else
    warn "preflight_go2_ethernet no completo. Revisa $log_dir/preflight.log"
  fi
else
  info "Preflight omitido: auditoria sin cambios de red del host."
fi

phase "Entorno ROS/Unitree"
# shellcheck disable=SC1091
source "$repo_root/scripts/source_unitree_go2_env.sh"
export ROS_DOMAIN_ID="$domain_id"
unset ROS_LOCALHOST_ONLY
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
if ! validate_non_actuating_environment; then
  real_flags_status="FAIL"
  fail_soft "El entorno ROS cargado intento habilitar capacidad real."
  write_report "FAIL"
  exit 1
fi

{
  echo "ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-unset}"
  echo "RMW_IMPLEMENTATION=${RMW_IMPLEMENTATION:-unset}"
  echo "CYCLONEDDS_URI=${CYCLONEDDS_URI:-unset}"
  echo "ROS_LOCALHOST_ONLY=${ROS_LOCALHOST_ONLY:-unset}"
  echo "TFG_UNITREE_ROS2_SETUP_LOADED=${TFG_UNITREE_ROS2_SETUP_LOADED:-unset}"
  echo "TFG_UNITREE_ROS2_SETUP_MISSING=${TFG_UNITREE_ROS2_SETUP_MISSING:-unset}"
  command -v ros2 || true
} | tee "$log_dir/env.txt"

if [[ "${RMW_IMPLEMENTATION:-}" == "rmw_cyclonedds_cpp" ]]; then
  cyclonedds_status="PASS"
  pass "CycloneDDS activo."
else
  cyclonedds_status="FAIL"
  fail_soft "RMW no es CycloneDDS."
fi

if [[ -z "${ROS_LOCALHOST_ONLY:-}" || "${ROS_LOCALHOST_ONLY:-0}" == "0" ]]; then
  ros_network_status="PASS"
  pass "ROS_LOCALHOST_ONLY no bloquea red externa."
else
  ros_network_status="FAIL"
  fail_soft "ROS_LOCALHOST_ONLY esta activo; el host no descubrira el Go2 por red."
fi

if [[ -n "${TFG_UNITREE_ROS2_SETUP_LOADED:-}" ]]; then
  pass "Workspace Unitree ROS2 cargado."
else
  warn "Workspace Unitree ROS2 no cargado; puede faltar tipado de mensajes Go2 en el host."
fi

phase "Interfaz Ethernet y CycloneDDS"
if ip link show "$interface" >/dev/null 2>&1; then
  interface_status="PASS"
  pass "La interfaz solicitada existe: $interface."
  ip -brief addr show "$interface" | tee "$log_dir/interface.txt"
  carrier_file="/sys/class/net/$interface/carrier"
  if [[ -f "$carrier_file" && "$(cat "$carrier_file" 2>/dev/null || echo 0)" == "1" ]]; then
    pass "$interface tiene carrier fisico."
  else
    warn "$interface no tiene carrier; conecta y enciende el Go2 antes de la sesion."
  fi
  if ip -4 addr show dev "$interface" | grep -Eq 'inet 192\.168\.123\.[0-9]+/'; then
    pass "$interface tiene una direccion en la red 192.168.123.0/24."
  else
    warn "$interface no tiene IP 192.168.123.x; el preflight debe configurarla."
  fi
else
  interface_status="FAIL"
  fail_soft "La interfaz solicitada no existe en este host: $interface."
  ip -brief link >"$log_dir/interfaces_available.txt" 2>&1 || true
fi

cyclonedds_path=""
if [[ "${CYCLONEDDS_URI:-}" == file://* ]]; then
  cyclonedds_path="${CYCLONEDDS_URI#file://}"
fi
if [[ -n "$cyclonedds_path" && -f "$cyclonedds_path" ]]; then
  cp "$cyclonedds_path" "$log_dir/cyclonedds.xml"
  if grep -Fq "name=\"$interface\"" "$cyclonedds_path"; then
    pass "CycloneDDS esta ligado a la interfaz solicitada."
  else
    fail_soft "CycloneDDS no esta ligado a $interface: $cyclonedds_path"
  fi
else
  fail_soft "CYCLONEDDS_URI no referencia un fichero local verificable."
fi

phase "Ping robot conocido"
if [[ "$run_ping" == "yes" ]]; then
  for robot_ip in ${TFG_GO2_ROBOT_IPS:-192.168.123.18 192.168.123.161}; do
    if ping -c 1 -W 2 "$robot_ip" >"$log_dir/ping_$robot_ip.txt" 2>&1; then
      pass "Ping OK a $robot_ip."
    else
      warn "Sin ping a $robot_ip. Revisa cable, IP de host o robot encendido."
    fi
  done
else
  info "Ping robot omitido por opcion de auditoria."
fi

phase "ROS graph de solo lectura"
topic_list_ok="false"
node_list_ok="false"
if run_timeout "$log_dir/topics.txt" ros2 topic list && [[ -s "$log_dir/topics.txt" ]]; then
  topic_list_ok="true"
  ros_graph_status="PASS"
  pass "ros2 topic list devolvio datos."
else
  warn "ros2 topic list no devolvio datos en ${timeout_seconds}s."
  : >"$log_dir/topics.txt"
fi

if run_timeout "$log_dir/nodes.txt" ros2 node list && [[ -s "$log_dir/nodes.txt" ]]; then
  node_list_ok="true"
  pass "ros2 node list devolvio datos."
else
  warn "ros2 node list no devolvio nodos en ${timeout_seconds}s."
  : >"$log_dir/nodes.txt"
fi
if [[ "$topic_list_ok" != "true" || "$node_list_ok" != "true" ]]; then
  ros_graph_status="WARN"
fi

echo "Topics principales detectados:"
sed -n '1,80p' "$log_dir/topics.txt"

phase "Capacidades reales exportadas"
if ! "$python_bin" - "$contract_path" "$log_dir" <<'PY'
from __future__ import annotations

import json
import ast
import importlib.util
import re
import sys
from pathlib import Path

import yaml


contract_path = Path(sys.argv[1])
log_dir = Path(sys.argv[2])
repo_root = contract_path.parents[2]
contract = json.loads(contract_path.read_text(encoding="utf-8"))


def require(condition: object, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def read_python(path: Path) -> tuple[str, ast.Module]:
    source = path.read_text(encoding="utf-8")
    return source, ast.parse(source, filename=str(path))


def module_constants(tree: ast.Module) -> dict[str, object]:
    constants: dict[str, object] = {}
    for statement in tree.body:
        if not isinstance(statement, (ast.Assign, ast.AnnAssign)):
            continue
        targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
        value = statement.value
        if value is None:
            continue
        try:
            literal = ast.literal_eval(value)
        except (TypeError, ValueError):
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                constants[target.id] = literal
    return constants


profiles = contract.get("profiles")
require(isinstance(profiles, dict) and profiles, "profiles debe ser un objeto no vacio")
safe_profile = profiles.get("HARDWARE_SAFE_LAB")
require(
    isinstance(safe_profile, dict) and safe_profile.get("actuating") is False,
    "HARDWARE_SAFE_LAB debe permanecer no actuante",
)
actuating_enables: set[str] = set()
for profile_name, profile in profiles.items():
    require(isinstance(profile, dict), f"perfil invalido: {profile_name}")
    if profile.get("actuating") is not True:
        continue
    enabled_by = profile.get("enabled_by")
    require(
        isinstance(enabled_by, str)
        and re.fullmatch(r"TFG_GO2_REAL_[A-Z0-9_]*ENABLE=1", enabled_by),
        f"{profile_name} no declara un flag real fail-closed valido",
    )
    actuating_enables.add(enabled_by)
require(
    {
        "TFG_GO2_REAL_MOTION_ENABLE=1",
        "TFG_GO2_REAL_NAV_ENABLE=1",
        "TFG_GO2_REAL_ARM_ENABLE=1",
        "TFG_GO2_REAL_FULL_ENABLE=1",
    } <= actuating_enables,
    "faltan flags reales obligatorios en el contrato",
)
transport = contract.get("command_transport")
require(isinstance(transport, dict), "command_transport debe ser un objeto")
require(transport.get("default") == "audit_log", "command_transport debe fallar a audit_log")
transport_options = transport.get("options")
require(isinstance(transport_options, dict), "faltan opciones de command_transport")
ros_transport = transport_options.get("ros2_topic")
require(isinstance(ros_transport, dict), "falta el transporte ros2_topic protegido")
required_env = ros_transport.get("required_env")
require(
    isinstance(required_env, dict)
    and required_env.get("TFG_GO2_ALLOW_SUPERVISED_PUBLISH") == "1",
    "ros2_topic debe exigir publicacion supervisada explicita",
)

adapter_path = repo_root / "ros2_ws/src/bridges/go2_bridge/go2_bridge/action_state_adapter.py"
adapter_node_path = repo_root / "ros2_ws/src/bridges/go2_bridge/go2_bridge/action_state_adapter_node.py"
bridge_launcher_path = repo_root / "scripts/run_go2_command_bridge.sh"
adapter_source, adapter_tree = read_python(adapter_path)
adapter_constants = module_constants(adapter_tree)
require(adapter_constants.get("ACTION_STATE_TOPIC") == "/tfg/hri/action_state", "action_state topic invalido")
require(
    adapter_constants.get("BRIDGE_STATUS_TOPIC") == "/tfg/go2/command_bridge/status",
    "bridge status topic invalido",
)
require(
    adapter_constants.get("ACTION_STATE_SOURCE") == "go2_bridge.authenticated_action_state",
    "action_state source no autenticado",
)
require(
    adapter_constants.get("ACTION_STATE_EVIDENCE_CONTRACT")
    == "authenticated_correlated_go2_execution_v1",
    "action_state evidence contract invalido",
)
adapter_classes = {
    node.name for node in adapter_tree.body if isinstance(node, ast.ClassDef)
}
require(
    "AuthenticatedGo2ActionStateAdapter" in adapter_classes,
    "falta AuthenticatedGo2ActionStateAdapter",
)
for marker in (
    "EnvelopeAuthorityVerifier",
    "PhysicalCompletionAuthorityVerifier",
    "self._command_verifier.verify(envelope)",
    "self._completion_verifier.verify(payload)",
):
    require(marker in adapter_source, f"falta invariante de firma/correlacion: {marker}")

adapter_node_source, adapter_node_tree = read_python(adapter_node_path)
require(adapter_node_tree.body, "action_state_adapter_node vacio")
for marker in (
    "build_authenticated_adapter_from_env",
    "self.read_only = True",
    "self.control_capable = False",
    '"command_topic"',
    '"bridge_status_topic"',
    '"action_state_topic"',
):
    require(marker in adapter_node_source, f"falta invariante del nodo action-state: {marker}")

bridge_launcher = bridge_launcher_path.read_text(encoding="utf-8")
for marker in (
    'adapter_module="go2_bridge.action_state_adapter_node"',
    "TFG_GO2_ACTION_STATE_ADAPTER_PID_FILE",
    'if [[ "$pid_file" == "$adapter_pid_file" ]]',
    'if [[ "$backend" == "sdk2" ]]',
    '"$python_bin" -m "$adapter_module"',
    'wait -n -p finished_pid "$bridge_pid" "$adapter_pid"',
):
    require(marker in bridge_launcher, f"launcher no gestiona action-state de forma cerrada: {marker}")

perception_config_path = repo_root / "config/perception/yolo26.yaml"
perception_config = yaml.safe_load(perception_config_path.read_text(encoding="utf-8"))
parameters = perception_config.get("perception_bridge", {}).get("ros__parameters", {})
require(isinstance(parameters, dict), "config de percepcion sin ros__parameters")
topics = parameters.get("topics")
require(isinstance(topics, dict), "config de percepcion sin topics")
expected_perception_topics = {
    "image": "/tfg/orbital/color/image_raw",
    "depth": "/tfg/orbital/aligned_depth_to_color/image_raw",
    "camera_info": "/tfg/orbital/color/camera_info",
    "scan": "/scan",
}
require(topics == expected_perception_topics, "topics primarios de percepcion no son los orbitales")
camera = parameters.get("camera")
require(
    isinstance(camera, dict)
    and camera.get("source_mode") == "external_rgbd_map"
    and camera.get("alias") == "primary_orbital_camera"
    and camera.get("calibration_manifest") == "",
    "la camara orbital debe arrancar 2D y sin extrinsecos inventados",
)
require(
    parameters.get("depth_aligned_to_color") is True,
    "la D455 primaria exige depth registrado al RGB",
)
lidar = parameters.get("lidar")
require(
    isinstance(lidar, dict)
    and lidar.get("enabled") is False
    and lidar.get("calibration_validated") is False,
    "LiDAR stock debe permanecer deshabilitado sin calibracion",
)

launch_path = repo_root / "ros2_ws/src/bridges/perception_bridge/launch/perception_bridge.launch.py"
launch_source, launch_tree = read_python(launch_path)
require(launch_tree.body, "launch de percepcion vacio")
for marker in (
    'LaunchConfiguration("scan_topic")',
    'DeclareLaunchArgument("scan_topic", default_value="/scan")',
    '"topics.scan": scan_topic',
    '"lidar.enabled": ParameterValue(lidar_enabled, value_type=bool)',
    '"lidar.calibration_validated": ParameterValue(',
):
    require(marker in launch_source, f"launch de percepcion pierde contrato scan: {marker}")

perception_node_path = repo_root / "ros2_ws/src/bridges/perception_bridge/perception_bridge/yolo26_perception_node.py"
perception_node_source, perception_node_tree = read_python(perception_node_path)
perception_node_constants = module_constants(perception_node_tree)
require(
    perception_node_constants.get("PERCEPTION_HEALTH_TOPIC") == "/tfg/perception/health",
    "perception health topic invalido",
)
for marker in (
    "PERCEPTION_INVENTORY_TOPIC",
    "self.inventory_publisher = self.create_publisher(",
    "self.health_publisher = self.create_publisher(",
    '"topics.scan": "/scan"',
    "self.scan_subscription = (",
    "if self.lidar_enabled",
):
    require(marker in perception_node_source, f"nodo de percepcion pierde contrato: {marker}")

contracts_path = repo_root / "ros2_ws/src/bridges/perception_bridge/perception_bridge/contracts.py"
_contracts_source, contracts_tree = read_python(contracts_path)
contracts_constants = module_constants(contracts_tree)
require(
    contracts_constants.get("PERCEPTION_INVENTORY_TOPIC") == "/tfg/perception/detections",
    "perception inventory topic invalido",
)

scan_gate_path = repo_root / "ros2_ws/src/bridges/perception_bridge/perception_bridge/scan_gate.py"
spec = importlib.util.spec_from_file_location("_tfg_static_scan_gate", scan_gate_path)
require(spec is not None and spec.loader is not None, "no se pudo cargar scan_gate")
scan_gate = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = scan_gate
spec.loader.exec_module(scan_gate)
empty_inputs = scan_gate.ScanGateInputs()
require(not scan_gate.gate_action("approach_object", empty_inputs).allowed, "scan-first no bloquea sin inventario")
require(scan_gate.gate_action("stop", empty_inputs).allowed, "scan-first bloquea parada prioritaria")
unvalidated_hardware = scan_gate.ScanGateInputs(
    inventory_available=True,
    detection_count=1,
    localized_count=1,
    validated_count=0,
    inventory_age_s=0.0,
    require_localized=True,
)
require(
    not scan_gate.gate_action("approach_object", unvalidated_hardware).allowed,
    "scan-first hardware acepta observacion 3D no validada",
)

required_first_lab_topics = [
    "/tfg/hri/action_state",
    "/tfg/perception/detections",
    "/tfg/perception/health",
    "/scan",
]
(log_dir / "required_first_lab_topics.txt").write_text(
    "\n".join(required_first_lab_topics) + "\n", encoding="utf-8"
)
(log_dir / "local_contracts.json").write_text(
    json.dumps(
        {
            "schema": "tfg.go2-static-local-contracts.v1",
            "activation_effect": "none",
            "managed_signed_action_state_adapter": "PASS",
            "scan_first_perception": "PASS",
            "real_enable_contracts": sorted(actuating_enables),
            "required_first_lab_topics": required_first_lab_topics,
        },
        indent=2,
        ensure_ascii=True,
        sort_keys=True,
    )
    + "\n",
    encoding="utf-8",
)

for field, filename in (
    ("observed_read_only_topics", "observed_read_only_topics.txt"),
    ("control_candidates_for_bridge", "control_candidates_for_bridge.txt"),
):
    topics = contract.get(field)
    if not isinstance(topics, list) or not topics:
        raise SystemExit(f"{field} debe ser una lista no vacia")
    if any(not isinstance(topic, str) or not topic.startswith("/") for topic in topics):
        raise SystemExit(f"{field} contiene un topic ROS invalido")
    if len(topics) != len(set(topics)):
        raise SystemExit(f"{field} contiene topics duplicados")
    (log_dir / filename).write_text("\n".join(topics) + "\n", encoding="utf-8")

(log_dir / "go2_real_adapter_contract_version.txt").write_text(
    str(contract["version"]) + "\n",
    encoding="utf-8",
)
PY
then
  contract_status="FAIL"
  fail_soft "No se pudo cargar el manifiesto protegido: $contract_path"
  write_report "FAIL"
  exit 1
fi
contract_status="PASS"
managed_action_state_status="PASS"
scan_first_perception_status="PASS"

mapfile -t topics_readonly <"$log_dir/observed_read_only_topics.txt"
mapfile -t topics_control_candidates <"$log_dir/control_candidates_for_bridge.txt"
contract_version="$(<"$log_dir/go2_real_adapter_contract_version.txt")"
pass "Contrato Go2 protegido cargado: $contract_version"
pass "Adaptador action-state firmado y gestionado: contrato local coherente."
pass "Scan-first/percepcion: contratos y topics locales coherentes."

for topic in "${topics_readonly[@]}"; do
  if topic_exists "$topic"; then
    pass "Lectura visible: $topic"
    ros2 topic info -v "$topic" >"$log_dir/topic_info_${topic//\//_}.txt" 2>&1 || true
  else
    warn "Lectura no visible ahora: $topic"
  fi
done

mapfile -t required_first_lab_topics <"$log_dir/required_first_lab_topics.txt"
for topic in "${required_first_lab_topics[@]}"; do
  if topic_exists "$topic"; then
    pass "Topic first-lab visible: $topic"
    ros2 topic info -v "$topic" >"$log_dir/topic_info_${topic//\//_}.txt" 2>&1 || true
  else
    warn "Topic first-lab no visible ahora: $topic"
  fi
done

for topic in "${topics_control_candidates[@]}"; do
  if topic_exists "$topic"; then
    info "Canal candidato de control visible, NO usado por este script: $topic"
    ros2 topic info -v "$topic" >"$log_dir/topic_info_${topic//\//_}.txt" 2>&1 || true
  else
    info "Canal candidato de control no visible ahora: $topic"
  fi
done

phase "Catalogo WebRTC verificado (referencia read-only)"
if "$python_bin" "$repo_root/tools/go2_webrtc_preflight.py" >"$log_dir/webrtc_catalog.json" 2>&1; then
  pass "Catalogo WebRTC coherente (control no publicable directo). Ver $log_dir/webrtc_catalog.json"
else
  warn "Catalogo WebRTC con incidencias. Revisa $log_dir/webrtc_catalog.json"
fi

phase "Probe especializado host-only"
if [[ "$run_probe" == "yes" ]]; then
  if "$repo_root/scripts/probe_go2_observability.sh" --interface "$interface" --timeout "$timeout_seconds" --domain "$domain_id" \
    >"$log_dir/probe_go2_observability.log" 2>&1; then
    pass "probe_go2_observability completado."
  else
    warn "probe_go2_observability no completo. Revisa $log_dir/probe_go2_observability.log"
  fi
else
  info "Probe especializado omitido por opcion de auditoria."
fi

phase "Comandos prohibidos en esta fase"
tee "$log_dir/blocked_motion_policy.txt" <<'EOF'
No ejecutar en HARDWARE_SAFE_LAB:
- ros2 topic pub /cmd_vel ...
- ros2 action send_goal /navigate_to_pose ...
- ros2 topic pub /api/sport/request ...
- ros2 topic pub /arm_Command ...

Permitido:
- ros2 topic list/info/echo sobre topicos de lectura.
- rosbag2 de observabilidad.
- panel de voz en modo HARDWARE con TFG_GO2_REAL_MOTION_ENABLE=0.
- snapshot/camara si el bridge host-only esta activo.

Fail-closed en este readiness:
- todos los TFG_GO2_REAL_*ENABLE deben ser 0/false/off o estar ausentes.
- TFG_GO2_ALLOW_SUPERVISED_PUBLISH y TFG_GO2_BRIDGE_ARMED deben estar desactivados.
- TFG_GO2_COMMAND_TRANSPORT solo puede ser audit_log.
- los perfiles HARDWARE_* actuantes se rechazan fuera de --bridge-preflight.

Para micro-movimiento real futuro:
- usar TFG_GO2_REAL_MOTION_ENABLE=1 solo con supervisor presente.
- mantener TFG_GO2_COMMAND_TRANSPORT=audit_log hasta validar el puente ROS.
EOF
no_motion_status="PASS"

status="PASS"
if (( fail_count > 0 )); then
  status="FAIL"
elif (( warn_count > 0 )); then
  status="WARN"
fi

write_report "$status"
finalized="true"

phase "Resumen"
cat "$log_dir/summary.txt"
echo
if [[ "$status" == "FAIL" || ( "$require_pass" == "yes" && "$status" != "PASS" ) ]]; then
  exit 1
fi
exit 0
