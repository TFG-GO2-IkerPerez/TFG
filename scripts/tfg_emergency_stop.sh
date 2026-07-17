#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
control_url="${TFG_CONTROL_CENTER_URL:-http://127.0.0.1:${TFG_CONTROL_CENTER_PORT:-8010}}"
gateway_url="${TFG_VOICE_GATEWAY_URL:-http://127.0.0.1:${VOICE_GATEWAY_PORT:-8000}}"
python_bin="$repo_root/.venv/bin/python"
[[ -x "$python_bin" ]] || python_bin="$(command -v python3)"
state_file="${TFG_CONTROL_CENTER_STATE_PATH:-$repo_root/var/control_center/state.json}"
bridge_pid_file="${TFG_GO2_BRIDGE_PID_FILE:-$repo_root/var/go2_lab_safe/command_bridge.pid}"
go2_safe_stop="${TFG_GO2_SAFE_STOP_SCRIPT:-$repo_root/scripts/stop_go2_lab_safe_voice.sh}"
simulation_stop="${TFG_SIM_EMERGENCY_STOP_SCRIPT:-$repo_root/scripts/emergency_stop_sim.sh}"
voice_stop="${TFG_VOICE_NAV2_STOP_SCRIPT:-$repo_root/scripts/stop_voice_nav2_demo.sh}"
simulation_runtime_root="${TFG_SIMULATION_RUNTIME_ROOT:-$repo_root/var/voice_nav2_demo}"
local_stop_timeout="${TFG_EMERGENCY_LOCAL_STOP_TIMEOUT:-45}"
response_file="$(mktemp)"
chmod 600 "$response_file"
trap 'rm -f "$response_file"' EXIT

if [[ ! "$local_stop_timeout" =~ ^[1-9][0-9]*$ ]] ||
  ((local_stop_timeout > 120)); then
  echo "[FAIL] TFG_EMERGENCY_LOCAL_STOP_TIMEOUT debe estar en 1..120s." >&2
  exit 2
fi

sanitize_environment() {
  local name=""
  while IFS= read -r name; do
    case "$name" in
      *KEY* | *TOKEN* | *SECRET* | *PASSWORD* | *CREDENTIAL* | *AUTH* | *COOKIE* | \
        HTTP_PROXY | HTTPS_PROXY | ALL_PROXY | http_proxy | https_proxy | all_proxy)
        unset "$name" 2>/dev/null || true
        ;;
    esac
  done < <(compgen -e)
  export NO_PROXY='127.0.0.1,localhost,::1'
  export no_proxy="$NO_PROXY"
}

validate_loopback_url() {
  "$python_bin" - "$1" <<'PY'
import ipaddress
import sys
from urllib.parse import urlsplit

try:
    parsed = urlsplit(sys.argv[1])
    host = parsed.hostname or ""
    loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
except (ValueError, IndexError):
    raise SystemExit(1)
if (
    parsed.scheme != "http"
    or not loopback
    or parsed.username is not None
    or parsed.password is not None
    or parsed.path not in ("", "/")
    or parsed.query
    or parsed.fragment
):
    raise SystemExit(1)
PY
}

process_cmdline() {
  local pid="$1"
  tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null || true
}

is_current_user_process() {
  local pid="$1"
  local owner=""
  [[ "$pid" =~ ^[1-9][0-9]*$ ]] || return 1
  [[ -d "/proc/$pid" ]] || return 1
  owner="$(stat -c '%u' "/proc/$pid" 2>/dev/null || true)"
  [[ "$owner" == "$(id -u)" ]]
}

is_command_bridge_process() {
  local pid="$1"
  local cmdline=""
  is_current_user_process "$pid" || return 1
  cmdline="$(process_cmdline "$pid")"
  [[ "$cmdline" =~ (^|[[:space:]/])go2_bridge\.command_bridge([[:space:]]|$) ]]
}

active_command_bridge_pids() {
  local proc_dir=""
  local pid=""
  for proc_dir in /proc/[0-9]*; do
    pid="${proc_dir##*/}"
    if is_command_bridge_process "$pid"; then
      printf '%s\n' "$pid"
    fi
  done
}

managed_simulation_pid_matches() {
  local name="$1"
  local pid="$2"
  local cmdline=""
  is_current_user_process "$pid" || return 1
  cmdline="$(process_cmdline "$pid")"
  case "$name" in
    GAZEBO_SERVER_PID) [[ "$cmdline" =~ (^|[[:space:]/])(gzserver|gazebo)([[:space:]]|$) ]] ;;
    ROBOT_STATE_PUBLISHER_PID) [[ "$cmdline" == *"robot_state_publisher"* ]] ;;
    NAV2_PID) [[ "$cmdline" == *"nav2"* || "$cmdline" == *"navigation_launch.py"* ]] ;;
    KEEPOUT_MASK_PID) [[ "$cmdline" == *"map_server"* || "$cmdline" == *"keepout"* ]] ;;
    FILTER_INFO_PID) [[ "$cmdline" == *"costmap_filter_info"* ]] ;;
    COLLISION_MONITOR_PID) [[ "$cmdline" == *"collision_monitor"* ]] ;;
    FILTER_LIFECYCLE_PID) [[ "$cmdline" == *"lifecycle_manager"* ]] ;;
    HRI_PID) [[ "$cmdline" == *"voice_orchestrator"* || "$cmdline" == *"hri_adapter"* ]] ;;
    *) return 1 ;;
  esac
}

has_active_managed_simulation() {
  local pid_file=""
  local name=""
  local pid=""
  [[ -d "$simulation_runtime_root" ]] || return 1
  while IFS= read -r -d '' pid_file; do
    while IFS='=' read -r name pid; do
      [[ "$pid" =~ ^[1-9][0-9]*$ ]] || continue
      if managed_simulation_pid_matches "$name" "$pid"; then
        return 0
      fi
    done <"$pid_file"
  done < <(find "$simulation_runtime_root" -mindepth 2 -maxdepth 2 \
    -type f -name pids.env -print0 2>/dev/null)
  return 1
}

read_recorded_mode() {
  "$python_bin" - "$state_file" <<'PY'
import json
import sys
from pathlib import Path

try:
    payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError):
    print("")
else:
    print(str(payload.get("mode") or "").strip())
PY
}

parse_control_response() {
  "$python_bin" - "$response_file" <<'PY'
import json
import sys
from pathlib import Path

payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
state = payload.get("state") if isinstance(payload, dict) else {}
state = state if isinstance(state, dict) else {}
errors = payload.get("errors") if isinstance(payload, dict) else []
errors = errors if isinstance(errors, list) else [str(errors)]
print(str(state.get("mode") or ""))
print("yes" if payload.get("ros_stop_requested") is True else "no")
print("yes" if payload.get("physical_stop_confirmed") is True else "no")
print("yes" if payload.get("local_shutdown_completed") is True else "no")
print("; ".join(map(str, errors)))
PY
}

parse_gateway_response() {
  "$python_bin" - "$response_file" <<'PY'
import json
import re
import sys
from pathlib import Path

payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
stop = payload.get("emergency_stop") if isinstance(payload, dict) else {}
stop = stop if isinstance(stop, dict) else {}
command_id = str(stop.get("bridge_command_id") or "")
valid_id = bool(re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", command_id))
confirmed = (
    stop.get("sdk_stop_dispatched") is True
    and stop.get("sdk_stop_state") == "priority_stop_dispatched"
    and valid_id
)
print("yes" if confirmed else "no")
print(str(stop.get("sdk_stop_state") or "not_observed"))
print(str(stop.get("sdk_stop_error") or ""))
PY
}

run_bounded_script() {
  local label="$1"
  shift
  if [[ ! -x "$1" ]]; then
    echo "[FAIL] No existe un cierre local ejecutable para $label: $1" >&2
    return 1
  fi
  if timeout --kill-after=2s "$local_stop_timeout" "$@"; then
    return 0
  fi
  echo "[FAIL] El cierre local $label fallo o supero ${local_stop_timeout}s." >&2
  return 1
}

sanitize_environment

mode="$(read_recorded_mode)"
physical_dispatch_confirmed="no"
physical_inactivity_confirmed="no"
local_shutdown_completed="no"
control_reached="no"
gateway_reached="no"
api_error=""

if validate_loopback_url "$control_url"; then
  if curl --noproxy '*' --connect-timeout 1 --max-time 4 -fsS -X POST \
    "$control_url/api/control/emergency-stop" >"$response_file"; then
    control_reached="yes"
    mapfile -t fields < <(parse_control_response)
    [[ -n "${fields[0]:-}" ]] && mode="${fields[0]}"
    physical_dispatch_confirmed="${fields[1]:-no}"
    physical_inactivity_confirmed="${fields[2]:-no}"
    local_shutdown_completed="${fields[3]:-no}"
    api_error="${fields[4]:-}"
    echo "[INFO] Centro de Control: modo=${mode:-desconocido}, ruta=emergency-stop"
  fi
else
  echo "[FAIL] TFG_CONTROL_CENTER_URL debe ser HTTP loopback sin credenciales." >&2
fi

if [[ "$control_reached" == "no" ]]; then
  echo "[WARN] Centro de Control no disponible; probando gateway local." >&2
  if validate_loopback_url "$gateway_url"; then
    if curl --noproxy '*' --connect-timeout 1 --max-time 3 -fsS -X POST \
      "$gateway_url/api/emergency-stop" >"$response_file"; then
      gateway_reached="yes"
      mapfile -t fields < <(parse_gateway_response)
      physical_dispatch_confirmed="${fields[0]:-no}"
      if [[ "$physical_dispatch_confirmed" == "yes" ]]; then
        echo "[PASS] Gateway: StopMove prioritario despachado al bridge SDK2 con command_id correlacionado."
      else
        api_error="gateway StopMove state=${fields[1]:-not_observed} ${fields[2]:-}"
      fi
    fi
  else
    echo "[FAIL] TFG_VOICE_GATEWAY_URL debe ser HTTP loopback sin credenciales." >&2
  fi
fi

managed_bridge_pid=""
bridge_registry_error="no"
unmanaged_bridge_pids=()
if [[ -f "$bridge_pid_file" ]]; then
  IFS= read -r managed_bridge_pid <"$bridge_pid_file" || true
  if [[ ! "$managed_bridge_pid" =~ ^[1-9][0-9]*$ ]]; then
    echo "[WARN] El PID file del command bridge es invalido; se elimina." >&2
    rm -f "$bridge_pid_file"
    managed_bridge_pid=""
  elif ! kill -0 "$managed_bridge_pid" 2>/dev/null; then
    rm -f "$bridge_pid_file"
    managed_bridge_pid=""
  elif ! is_command_bridge_process "$managed_bridge_pid"; then
    echo "[FAIL] El PID vivo registrado no pertenece al command bridge del usuario actual." >&2
    bridge_registry_error="yes"
  fi
fi

while IFS= read -r candidate_pid; do
  [[ -n "$candidate_pid" ]] || continue
  if [[ -z "$managed_bridge_pid" || "$candidate_pid" != "$managed_bridge_pid" ]]; then
    unmanaged_bridge_pids+=("$candidate_pid")
  fi
done < <(active_command_bridge_pids)

if ((${#unmanaged_bridge_pids[@]} > 0)); then
  echo "[FAIL] Hay command bridges Go2 vivos sin un PID gestionado verificable: ${unmanaged_bridge_pids[*]}." >&2
  bridge_registry_error="yes"
fi

managed_simulation="no"
if has_active_managed_simulation; then
  managed_simulation="yes"
  [[ -n "$mode" ]] || mode="SIMULATION_MANAGED"
  echo "[WARN] Estado API ausente; un runtime de simulacion gestionado autoriza su teardown." >&2
fi

if [[ "$bridge_registry_error" == "yes" || -n "$managed_bridge_pid" ||
  "$managed_simulation" == "yes" ]]; then
  local_shutdown_completed="no"
fi

if [[ "$local_shutdown_completed" != "yes" ]]; then
  local_failure="no"
  if [[ "$bridge_registry_error" == "no" ]]; then
    if ! TFG_GO2_BRIDGE_PID_FILE="$bridge_pid_file" \
      run_bounded_script "Go2" "$go2_safe_stop"; then
      local_failure="yes"
    fi
  else
    local_failure="yes"
  fi

  if [[ "$mode" == SIMULATION* && "$bridge_registry_error" == "no" ]]; then
    echo "[WARN] Aplicando exclusivamente el stop de movimiento de simulacion." >&2
    if ! run_bounded_script "movimiento de simulacion" "$simulation_stop"; then
      local_failure="yes"
    fi
  fi

  if ! run_bounded_script "runtime voz/Nav2" "$voice_stop"; then
    local_failure="yes"
  fi
  [[ "$local_failure" == "no" ]] && local_shutdown_completed="yes"
fi

if [[ "$local_shutdown_completed" != "yes" ]]; then
  echo "[FAIL] La parada completo sus intentos, pero queda runtime local sin confirmar." >&2
  [[ -n "$api_error" ]] && echo "[FAIL] $api_error" >&2
  exit 5
fi

echo "[PASS] Cierre local completado; no queda runtime gestionado confirmado como activo."

hardware_possible="no"
if [[ "$mode" == HARDWARE* || -n "$managed_bridge_pid" ||
  ${#unmanaged_bridge_pids[@]} -gt 0 || "$gateway_reached" == "yes" ]]; then
  hardware_possible="yes"
fi

if [[ "$hardware_possible" == "yes" ]]; then
  if [[ "$physical_dispatch_confirmed" != "yes" ]]; then
    echo "[FAIL] No se confirmo un StopMove SDK2 prioritario y correlacionado." >&2
    [[ -n "$api_error" ]] && echo "[FAIL] $api_error" >&2
    echo "[SAFETY] Acciona y verifica la parada fisica antes de acercarte al robot." >&2
    exit 4
  fi
  echo "[PASS] Solicitud prioritaria de parada despachada por la ruta hardware fija."
  if [[ "$physical_inactivity_confirmed" != "yes" ]]; then
    echo "[SAFETY] El software no acredita inmovilidad fisica; verificala presencialmente."
  fi
  exit 0
fi

if [[ "$mode" == IDLE || "$mode" == SIMULATION* || "$managed_simulation" == "yes" ]]; then
  echo "[PASS] Parada y teardown de simulacion solicitados."
  exit 0
fi

echo "[FAIL] No se pudo excluir hardware porque el modo anterior es desconocido." >&2
echo "[SAFETY] El cierre local termino; verifica la parada fisica si habia un Go2 conectado." >&2
exit 4
