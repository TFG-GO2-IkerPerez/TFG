#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
port="8000"
startup_timeout="${TFG_DISCOVERY_SMOKE_STARTUP_TIMEOUT_S:-1200}"
scan_timeout="${TFG_DISCOVERY_SMOKE_SCAN_TIMEOUT_S:-210}"
action_timeout="${TFG_DISCOVERY_SMOKE_ACTION_TIMEOUT_S:-120}"
workflow_timeout="${TFG_DISCOVERY_SMOKE_WORKFLOW_TIMEOUT_S:-600}"
cleanup_timeout="${TFG_DISCOVERY_SMOKE_CLEANUP_TIMEOUT_S:-45}"
graceful_stop_timeout="${TFG_DISCOVERY_SMOKE_GRACEFUL_STOP_TIMEOUT_S:-10}"
discovery_seed="${TFG_DISCOVERY_SEED:-42}"
discovery_min_objects="${TFG_DISCOVERY_MIN_OBJECTS:-8}"
discovery_max_objects="${TFG_DISCOVERY_MAX_OBJECTS:-8}"
ros_domain_id="${TFG_SIM_ROS_DOMAIN_ID:-42}"
rmw_implementation="${TFG_SIM_RMW_IMPLEMENTATION:-rmw_cyclonedds_cpp}"
robot_profile="go2_visual"
owned_demo=0
work_dir=""
run_completed=0
termination_signal=""

usage() {
  cat <<'EOF'
Uso:
  ./scripts/smoke_lab_discovery_hri.sh [--robot-profile go2_visual|turtlebot_legacy]

El smoke usa go2_visual salvo que el legado se solicite de forma explicita.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --robot-profile)
      [[ $# -ge 2 ]] || { printf '[FAIL] Falta valor para --robot-profile.\n' >&2; exit 2; }
      robot_profile="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf '[FAIL] Opcion no soportada: %s\n' "$1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

case "$robot_profile" in
  go2_visual|turtlebot_legacy) ;;
  *)
    printf '[FAIL] Perfil de robot no soportado: %s\n' "$robot_profile" >&2
    exit 2
    ;;
esac

log() {
  printf '[TFG] %s\n' "$*"
}

fail() {
  printf '[FAIL] %s\n' "$*" >&2
  exit 1
}

require_positive_integer() {
  local name="$1"
  local value="$2"
  if [[ ! "$value" =~ ^[1-9][0-9]*$ ]]; then
    fail "$name debe ser un entero positivo; recibido: $value"
  fi
}

require_non_negative_integer() {
  local name="$1"
  local value="$2"
  if [[ ! "$value" =~ ^[0-9]+$ ]]; then
    fail "$name debe ser un entero no negativo; recibido: $value"
  fi
}

for command_name in bash curl mktemp pgrep python3 tee timeout; do
  command -v "$command_name" >/dev/null 2>&1 || fail "Falta comando requerido: $command_name"
done

require_positive_integer TFG_DISCOVERY_SMOKE_STARTUP_TIMEOUT_S "$startup_timeout"
require_positive_integer TFG_DISCOVERY_SMOKE_SCAN_TIMEOUT_S "$scan_timeout"
require_positive_integer TFG_DISCOVERY_SMOKE_ACTION_TIMEOUT_S "$action_timeout"
require_positive_integer TFG_DISCOVERY_SMOKE_WORKFLOW_TIMEOUT_S "$workflow_timeout"
require_positive_integer TFG_DISCOVERY_SMOKE_CLEANUP_TIMEOUT_S "$cleanup_timeout"
require_positive_integer TFG_DISCOVERY_SMOKE_GRACEFUL_STOP_TIMEOUT_S "$graceful_stop_timeout"
require_positive_integer TFG_DISCOVERY_MIN_OBJECTS "$discovery_min_objects"
require_positive_integer TFG_DISCOVERY_MAX_OBJECTS "$discovery_max_objects"
require_non_negative_integer TFG_SIM_ROS_DOMAIN_ID "$ros_domain_id"
[[ "$rmw_implementation" == "rmw_cyclonedds_cpp" ]] || \
  fail "TFG_SIM_RMW_IMPLEMENTATION debe ser rmw_cyclonedds_cpp para usar el mismo DDS local del runtime."
if [[ ! "$discovery_seed" =~ ^-?[0-9]+$ ]]; then
  fail "TFG_DISCOVERY_SEED debe ser un entero; recibido: $discovery_seed"
fi
if (( discovery_min_objects > discovery_max_objects )); then
  fail "TFG_DISCOVERY_MIN_OBJECTS no puede superar TFG_DISCOVERY_MAX_OBJECTS."
fi
if (( graceful_stop_timeout > cleanup_timeout )); then
  fail "TFG_DISCOVERY_SMOKE_GRACEFUL_STOP_TIMEOUT_S no puede superar TFG_DISCOVERY_SMOKE_CLEANUP_TIMEOUT_S."
fi
minimum_workflow_timeout=$((scan_timeout * 2 + action_timeout))
if (( workflow_timeout < minimum_workflow_timeout )); then
  fail "TFG_DISCOVERY_SMOKE_WORKFLOW_TIMEOUT_S debe cubrir dos exploraciones y una accion (${minimum_workflow_timeout}s minimo)."
fi

guard_safe_simulation_env() {
  local env_file="$repo_root/.env"
  [[ -f "$env_file" ]] || return 0

  python3 - "$env_file" <<'PY'
from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path


env_file = Path(sys.argv[1])
unsafe: list[str] = []
assignments: dict[str, tuple[str, int]] = {}
name_re = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

for line_number, raw_line in enumerate(
    env_file.read_text(encoding="utf-8").splitlines(), 1
):
    line = raw_line.strip()
    if not line or line.startswith("#"):
        continue
    if line.startswith("export "):
        line = line[len("export ") :].lstrip()
    if "=" not in line:
        continue
    name, raw_value = line.split("=", 1)
    name = name.strip()
    if not name_re.match(name):
        continue
    try:
        parsed = shlex.split(raw_value, comments=False, posix=True)
        value = parsed[0] if parsed else ""
    except ValueError:
        value = raw_value.strip().strip('"').strip("'")
    assignments[name] = (value.strip(), line_number)


def note(name: str, reason: str) -> None:
    value, line_number = assignments[name]
    unsafe.append(f"{env_file}:{line_number}: {name}={value!r} -> {reason}")


target = assignments.get("TFG_TARGET_MODE")
if target is not None and target[0].upper() != "SIMULATION":
    note("TFG_TARGET_MODE", "este smoke solo puede arrancar en SIMULATION")

truthy = {"1", "true", "yes", "on", "y", "si"}
for flag in (
    "TFG_GO2_REAL_MOTION_ENABLE",
    "TFG_GO2_REAL_NAV_ENABLE",
    "TFG_GO2_REAL_ARM_ENABLE",
    "TFG_GO2_REAL_FULL_ENABLE",
):
    if flag in assignments and assignments[flag][0].strip().lower() in truthy:
        note(flag, "no se permiten flags reales en lab_discovery smoke")

for flag in ("TFG_SIM_ROS_LOCALHOST_ONLY", "ROS_LOCALHOST_ONLY"):
    if flag in assignments and assignments[flag][0] != "1":
        note(flag, "ROS debe quedar limitado a localhost para no descubrir un robot real")

for flag in (
    "TFG_SIM_CYCLONEDDS_URI",
    "TFG_SIM_VOICE_GATEWAY_CYCLONEDDS_URI",
    "VOICE_GATEWAY_CYCLONEDDS_URI",
):
    if flag in assignments and assignments[flag][0]:
        note(flag, "no se acepta una configuracion DDS personalizada en este smoke")

if unsafe:
    print("[FAIL] .env contiene configuracion incompatible con un smoke seguro:", file=sys.stderr)
    for item in unsafe:
        print(f"  - {item}", file=sys.stderr)
    raise SystemExit(1)
PY
}

check_no_existing_demo() {
  local pid_file="$repo_root/var/voice_nav2_demo/latest/pids.env"
  local live_pid=""
  local live_name=""

  if pgrep -x gzserver >/dev/null 2>&1; then
    fail "Ya hay una simulacion Gazebo activa; no se tocara una sesion ajena. Parala antes de ejecutar este smoke."
  fi

  if curl -fsS --max-time 2 "http://127.0.0.1:${port}/api/health" >/dev/null 2>&1; then
    fail "Ya hay un Voice Gateway activo en 127.0.0.1:${port}; no se parara una sesion ajena."
  fi

  if [[ -f "$pid_file" ]]; then
    while IFS='=' read -r name pid; do
      [[ -n "${pid:-}" ]] || continue
      if kill -0 "$pid" >/dev/null 2>&1; then
        live_name="$name"
        live_pid="$pid"
        break
      fi
    done <"$pid_file"
  fi
  if [[ -n "$live_pid" ]]; then
    fail "Hay una demo previa viva (${live_name}=${live_pid}); no se ejecutara stop sobre procesos ajenos."
  fi
}

guard_safe_simulation_env
check_no_existing_demo

work_dir="$(mktemp -d "${TMPDIR:-/tmp}/tfg-lab-discovery-smoke.XXXXXX")"
launcher_log="$work_dir/launcher.log"

process_has_repo_marker() {
  local pid="$1"
  [[ -r "/proc/$pid/environ" ]] || return 1
  tr '\0' '\n' <"/proc/$pid/environ" 2>/dev/null | \
    grep -Fxq "TFG_REPO_ROOT=$repo_root"
}

owned_demo_runtime_alive() {
  local owner pid pattern
  local patterns=(
    "gzserver.*tfg_semantic_lab"
    "(^|[ /])gzclient([ ]|$)"
    "rviz2.*voice_nav2_sim_demo"
    "go2_visual_state_publisher.launch.py|turtlebot3_state_publisher_plain.launch.py"
    "(^|[ /])robot_state_publisher([ ]|$)"
    "(^|[ /])(amcl|behavior_server|bt_navigator|collision_monitor|controller_server|lifecycle_manager|map_server|planner_server|velocity_smoother|waypoint_follower)([ ]|$)"
    "costmap_filter_info_server|keepout_mask_server|lifecycle_manager_filters"
    "turtlebot_hri_adapter.*lab_(basic|semantic|obstacles|interaction|discovery|office|stress)"
    "(^|[ /])voice_orchestrator([ ]|$)"
    "voice_nav2_sim_demo.launch.py"
  )
  for pattern in "${patterns[@]}"; do
    while read -r pid; do
      [[ -n "$pid" ]] || continue
      owner="$(stat -c '%u' "/proc/$pid" 2>/dev/null || true)"
      if [[ "$owner" == "$(id -u)" ]] && process_has_repo_marker "$pid"; then
        return 0
      fi
    done < <(pgrep -f -- "$pattern" 2>/dev/null || true)
  done
  return 1
}

compose_gateway_alive() {
  command -v docker >/dev/null 2>&1 || return 1
  docker compose -f "$repo_root/compose/compose.yaml" --profile hw-release \
    ps -q voice-gateway-hw-release 2>/dev/null | grep -q .
}

verify_demo_stopped() {
  local deadline=$((SECONDS + cleanup_timeout))
  local pid_file="$repo_root/var/voice_nav2_demo/latest/pids.env"
  local live_pid=""

  while (( SECONDS < deadline )); do
    if curl -fsS --max-time 2 "http://127.0.0.1:${port}/api/health" >/dev/null 2>&1; then
      sleep 1
      continue
    fi

    live_pid=""
    if [[ -f "$pid_file" ]]; then
      while IFS='=' read -r _ pid; do
        [[ -n "${pid:-}" ]] || continue
        if kill -0 "$pid" >/dev/null 2>&1; then
          live_pid="$pid"
          break
        fi
      done <"$pid_file"
    fi
    if [[ -z "$live_pid" ]] && \
      ! pgrep -x gzserver >/dev/null 2>&1 && \
      ! owned_demo_runtime_alive && \
      ! compose_gateway_alive; then
      return 0
    fi
    sleep 1
  done

  if curl -fsS --max-time 2 "http://127.0.0.1:${port}/api/health" >/dev/null 2>&1; then
    printf '[FAIL] El Voice Gateway sigue respondiendo tras la parada.\n' >&2
  fi
  if [[ -n "$live_pid" ]]; then
    printf '[FAIL] El PID registrado %s sigue vivo tras la parada.\n' "$live_pid" >&2
  fi
  if pgrep -x gzserver >/dev/null 2>&1; then
    printf '[FAIL] gzserver sigue vivo tras la parada.\n' >&2
  fi
  if owned_demo_runtime_alive; then
    printf '[FAIL] Quedan procesos hijos Nav2/Gazebo/RViz marcados por este repositorio.\n' >&2
  fi
  if compose_gateway_alive; then
    printf '[FAIL] El contenedor Voice Gateway del proyecto sigue activo.\n' >&2
  fi
  return 1
}

expected_owned_runtime_regex() {
  case "$1" in
    GAZEBO_SERVER_PID) printf '%s' '(^|[ /])gzserver([ ]|$).*tfg_semantic_lab' ;;
    ROBOT_STATE_PUBLISHER_PID) printf '%s' 'robot_state_publisher|go2_visual_state_publisher|turtlebot3_state_publisher_plain' ;;
    NAV2_PID) printf '%s' 'ros2 launch nav2_bringup bringup_launch.py|nav2_bringup.*bringup_launch.py' ;;
    KEEPOUT_MASK_PID) printf '%s' 'nav2_map_server map_server.*keepout_mask_server' ;;
    FILTER_INFO_PID) printf '%s' 'nav2_map_server costmap_filter_info_server' ;;
    COLLISION_MONITOR_PID) printf '%s' 'nav2_collision_monitor collision_monitor' ;;
    FILTER_LIFECYCLE_PID) printf '%s' 'nav2_lifecycle_manager lifecycle_manager.*lifecycle_manager_filters' ;;
    HRI_PID) printf '%s' 'ros2 launch bringup voice_nav2_sim_demo.launch.py' ;;
    *) return 1 ;;
  esac
}

graceful_runtime_processes_stopped() {
  local pid_file="$repo_root/var/voice_nav2_demo/latest/pids.env"
  local _name pid

  if pgrep -x gzserver >/dev/null 2>&1; then
    return 1
  fi
  [[ -f "$pid_file" ]] || return 0
  while IFS='=' read -r _name pid; do
    [[ -n "${pid:-}" ]] || continue
    if kill -0 "$pid" >/dev/null 2>&1; then
      return 1
    fi
  done <"$pid_file"
}

request_graceful_owned_shutdown() {
  local pid_file="$repo_root/var/voice_nav2_demo/latest/pids.env"
  local name pid expected_regex owner process_group cmdline
  local deadline=$((SECONDS + graceful_stop_timeout))
  local signaled=0

  [[ -f "$pid_file" ]] || return 0
  while IFS='=' read -r name pid; do
    [[ -n "${name:-}" && -n "${pid:-}" ]] || continue
    expected_regex="$(expected_owned_runtime_regex "$name" 2>/dev/null || true)"
    [[ -n "$expected_regex" ]] || continue
    [[ "$pid" =~ ^[0-9]+$ ]] && (( pid > 1 )) || continue
    kill -0 "$pid" >/dev/null 2>&1 || continue
    owner="$(stat -c '%u' "/proc/$pid" 2>/dev/null || true)"
    [[ "$owner" == "$(id -u)" ]] || continue
    process_group="$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d ' ' || true)"
    [[ "$process_group" == "$pid" ]] || continue
    cmdline="$(tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null || true)"
    [[ -n "$cmdline" && "$cmdline" =~ $expected_regex ]] || continue
    kill -TERM -- "-$pid" >/dev/null 2>&1 || continue
    signaled=1
  done <"$pid_file"

  (( signaled == 1 )) || return 0
  log "Esperando hasta ${graceful_stop_timeout}s el cierre SIGTERM de los grupos propios Gazebo/Nav2..."
  while (( SECONDS < deadline )); do
    if graceful_runtime_processes_stopped; then
      return 0
    fi
    sleep 1
  done
  return 0
}

stop_owned_demo() {
  local stop_rc=0
  (( owned_demo == 1 )) || return 0
  log "Parando la demo y verificando cierre de gateway y procesos registrados..."
  request_graceful_owned_shutdown
  if timeout --foreground --kill-after=5s "${cleanup_timeout}s" \
    bash "$repo_root/scripts/stop_voice_nav2_demo.sh"; then
    :
  else
    stop_rc=$?
    printf '[WARN] stop_voice_nav2_demo.sh termino con codigo %s; se exige la verificacion final propia.\n' "$stop_rc" >&2
  fi
  if ! verify_demo_stopped; then
    printf '[FAIL] La verificacion final encontro procesos o gateway de la demo tras la parada.\n' >&2
    return 1
  fi
  owned_demo=0
  if (( stop_rc != 0 )); then
    log "La verificacion final confirma que la demo propia quedo detenida pese al estado transitorio del stopper."
  fi
  log "Parada limpia verificada."
}

verify_runtime_transport() {
  local runtime_env="$repo_root/var/voice_nav2_demo/latest/runtime.env"
  local pid_file="$repo_root/var/voice_nav2_demo/latest/pids.env"
  local runtime_domain runtime_localhost runtime_dds hri_pid hri_env

  [[ -f "$runtime_env" ]] || fail "El runtime no publico runtime.env para verificar DDS."
  [[ -f "$pid_file" ]] || fail "El runtime no publico pids.env para verificar DDS."
  read -r runtime_domain runtime_localhost runtime_dds < <(
    bash -c 'source "$1"; printf "%s %s %s\\n" "$TFG_SIM_ROS_DOMAIN_ID" "$TFG_SIM_ROS_LOCALHOST_ONLY" "$TFG_SIM_CYCLONEDDS_URI"' \
      bash "$runtime_env"
  )
  [[ "$runtime_domain" == "$ros_domain_id" ]] || \
    fail "runtime.env uso ROS_DOMAIN_ID=$runtime_domain; se esperaba $ros_domain_id."
  [[ "$runtime_localhost" == "1" ]] || \
    fail "runtime.env no mantiene ROS local a localhost."
  [[ "$runtime_dds" == "file://$repo_root/var/voice_nav2_demo/"* ]] || \
    fail "runtime.env no uso el perfil CycloneDDS local generado por el runtime."
  [[ -f "${runtime_dds#file://}" ]] || fail "El perfil DDS declarado por runtime.env no existe."

  hri_pid="$(awk -F= '$1 == "HRI_PID" { print $2; exit }' "$pid_file")"
  if [[ -z "$hri_pid" ]] || ! kill -0 "$hri_pid" >/dev/null 2>&1; then
    fail "No hay HRI_PID vivo para verificar el entorno DDS del runtime."
  fi
  hri_env="$(tr '\0' '\n' <"/proc/$hri_pid/environ")"
  grep -Fx "ROS_DOMAIN_ID=$ros_domain_id" <<<"$hri_env" >/dev/null || \
    fail "El proceso HRI no usa ROS_DOMAIN_ID=$ros_domain_id."
  grep -Fx 'ROS_LOCALHOST_ONLY=1' <<<"$hri_env" >/dev/null || \
    fail "El proceso HRI no esta limitado a ROS_LOCALHOST_ONLY=1."
  grep -Fx "RMW_IMPLEMENTATION=$rmw_implementation" <<<"$hri_env" >/dev/null || \
    fail "El proceso HRI no usa $rmw_implementation."
  grep -Fx "CYCLONEDDS_URI=$runtime_dds" <<<"$hri_env" >/dev/null || \
    fail "El proceso HRI no usa el CYCLONEDDS_URI publicado por runtime.env."
  log "PASS: transporte runtime verificado: domain=$runtime_domain rmw=$rmw_implementation dds=$runtime_dds"
}

verify_clean_discovery_navigation() {
  local runtime_log_dir collision_log nav2_log baseline_file
  local collision_baseline nav2_baseline collision_delta nav2_delta
  runtime_log_dir="$(readlink -f "$repo_root/var/voice_nav2_demo/latest")"
  collision_log="$runtime_log_dir/collision_monitor.log"
  nav2_log="$runtime_log_dir/nav2.log"
  baseline_file="$work_dir/navigation-log-baseline.txt"

  [[ -s "$collision_log" ]] || fail "Falta el log vivo de collision_monitor."
  [[ -s "$nav2_log" ]] || fail "Falta el log vivo de Nav2."
  [[ -s "$baseline_file" ]] || fail "Falta la linea base de logs previa a la aproximacion discovery."
  read -r collision_baseline nav2_baseline <"$baseline_file"
  [[ "$collision_baseline" =~ ^[0-9]+$ && "$nav2_baseline" =~ ^[0-9]+$ ]] || \
    fail "La linea base de navegacion no es valida: $(cat "$baseline_file")."
  collision_delta="$work_dir/collision-monitor-approach.log"
  nav2_delta="$work_dir/nav2-approach.log"
  tail -n "+$((collision_baseline + 1))" "$collision_log" >"$collision_delta"
  tail -n "+$((nav2_baseline + 1))" "$nav2_log" >"$nav2_delta"

  if grep -Fq "Robot to stop due to PolygonStop" "$collision_delta"; then
    tail -n 60 "$collision_delta" >&2 || true
    fail "La aproximacion discovery entro en el poligono de parada."
  fi
  if grep -Eq "Failed to make progress|No valid trajectories|Goal failed" "$nav2_delta"; then
    tail -n 80 "$nav2_delta" >&2 || true
    fail "Nav2 necesito recuperacion o perdio una trayectoria en el laboratorio abierto."
  fi
  grep -Fq "Goal succeeded" "$nav2_delta" || \
    fail "Nav2 no dejo evidencia de llegada al objeto descubierto."
  log "PASS: aproximacion discovery limpia, sin stop ni recuperacion Nav2."
}

cleanup() {
  local rc=$?
  local cleanup_rc=0
  trap - EXIT HUP INT TERM
  if (( owned_demo == 1 )); then
    log "Limpieza de emergencia por salida anticipada..."
    if ! stop_owned_demo; then
      cleanup_rc=1
    fi
  fi
  if [[ -n "$work_dir" ]]; then
    rm -f -- "$launcher_log"
    rmdir -- "$work_dir" 2>/dev/null || true
  fi
  if (( rc == 0 && cleanup_rc == 0 && run_completed == 1 )) && [[ -z "$termination_signal" ]]; then
    log "[PASS] Smoke lab_discovery HRI completo."
  else
    (( rc != 0 )) || rc=1
  fi
  exit "$rc"
}

trap cleanup EXIT
trap 'termination_signal=HUP; exit 129' HUP
trap 'termination_signal=INT; exit 130' INT
trap 'termination_signal=TERM; exit 143' TERM

export TFG_DISCOVERY_SEED="$discovery_seed"
export TFG_DISCOVERY_MIN_OBJECTS="$discovery_min_objects"
export TFG_DISCOVERY_MAX_OBJECTS="$discovery_max_objects"
export TFG_TARGET_MODE="SIMULATION"
export TFG_GO2_REAL_MOTION_ENABLE="0"
export TFG_GO2_REAL_NAV_ENABLE="0"
export TFG_GO2_REAL_ARM_ENABLE="0"
export TFG_GO2_REAL_FULL_ENABLE="0"
export TFG_SIM_ROS_DOMAIN_ID="$ros_domain_id"
export TFG_SIM_ROS_LOCALHOST_ONLY="1"
export TFG_SIM_ROBOT_PROFILE="$robot_profile"
export ROS_DOMAIN_ID="$ros_domain_id"
export ROS_LOCALHOST_ONLY="1"
export RMW_IMPLEMENTATION="$rmw_implementation"
export TFG_SIM_VOICE_GATEWAY_CYCLONEDDS_URI=""
export VOICE_GATEWAY_CYCLONEDDS_URI=""
unset TFG_SIM_CYCLONEDDS_URI
unset CYCLONEDDS_URI

log "Smoke lab_discovery HRI"
log "Perfil=$robot_profile semilla=$TFG_DISCOVERY_SEED objetos=${TFG_DISCOVERY_MIN_OBJECTS}-${TFG_DISCOVERY_MAX_OBJECTS} timeout_arranque=${startup_timeout}s ROS_DOMAIN_ID=$TFG_SIM_ROS_DOMAIN_ID RMW_IMPLEMENTATION=$RMW_IMPLEMENTATION ROS_LOCALHOST_ONLY=$TFG_SIM_ROS_LOCALHOST_ONLY"
log "[1/8] Lanzando lab_discovery con voz mock, headless, sin navegador y ROS local..."
# El preflight garantiza que no habia una sesion ajena. Desde aqui, cualquier
# proceso parcial creado por el launcher pertenece al smoke y debe limpiarse
# aunque SSH o el launcher terminen antes de quedar listos.
owned_demo=1
if ! timeout --foreground --kill-after=20s "${startup_timeout}s" \
  bash "$repo_root/scripts/run_voice_nav2_demo.sh" \
    --backend mock \
    --robot-profile "$robot_profile" \
    --scenario lab_discovery \
    --headless \
    --no-browser 2>&1 | tee "$launcher_log"; then
  printf '[FAIL] El launcher no dejo lab_discovery listo. Ultimas lineas:\n' >&2
  tail -n 80 "$launcher_log" >&2 || true
  exit 1
fi

log "[2/8] Verificando que DDS, RMW y loopback coinciden con el runtime lanzado."
verify_runtime_transport
log "[3/8] Gateway listo; se verifica que siga en SIMULATION antes de enviar ordenes."
log "[4/8] Verificando inventario orbital inicial sin giro de la base."
log "[5/8] Consultando el inventario y probando el dialogo antes de un re-scan explicito."
if ! timeout --foreground --kill-after=5s "${workflow_timeout}s" env \
  VOICE_GATEWAY_PORT="$port" \
  SCAN_TIMEOUT_SECONDS="$scan_timeout" \
  ACTION_TIMEOUT_SECONDS="$action_timeout" \
  RUNTIME_LOG_DIR="$(readlink -f "$repo_root/var/voice_nav2_demo/latest")" \
  NAVIGATION_LOG_BASELINE_FILE="$work_dir/navigation-log-baseline.txt" \
  python3 - <<'PY'
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any


BASE = f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}"
SCAN_TIMEOUT = float(os.environ["SCAN_TIMEOUT_SECONDS"])
ACTION_TIMEOUT = float(os.environ["ACTION_TIMEOUT_SECONDS"])
TERMINAL_PHASES = {"completed", "failed", "blocked", "canceled", "emergency_stopped"}


def progress(message: str) -> None:
    print(f"[TFG] {message}", flush=True)


def fail(message: str, payload: object | None = None) -> None:
    detail = "" if payload is None else "\n" + json.dumps(
        payload, ensure_ascii=False, indent=2, sort_keys=True
    )
    raise SystemExit(f"[FAIL] {message}{detail}")


def request_json(
    path: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        error_body = exc.read().decode(errors="replace")
        raise SystemExit(
            f"[FAIL] HTTP {exc.code} en {method} {path}: {error_body}"
        ) from exc
    if not isinstance(body, dict):
        fail(f"Respuesta no estructurada en {method} {path}", body)
    return body


def expect_http_error(
    path: str,
    *,
    status: int,
    payload: dict[str, Any],
    timeout: float = 10.0,
) -> dict[str, Any]:
    request = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout):
            fail(f"Se esperaba HTTP {status} en POST {path}")
    except urllib.error.HTTPError as exc:
        body = json.loads(exc.read().decode())
        if exc.code != status:
            fail(f"HTTP inesperado en POST {path}: {exc.code}", body)
    if not isinstance(body, dict):
        fail(f"Error no estructurado en POST {path}", body)
    return body


def last_event_id() -> int:
    snapshot = request_json("/api/runtime/events-snapshot", timeout=5)
    result = 0
    for event in snapshot.get("events") or []:
        if not isinstance(event, dict):
            continue
        try:
            result = max(result, int(event.get("id", 0)))
        except (TypeError, ValueError):
            pass
    return result


def wait_for_action(
    expected_action: str, baseline_event_id: int, timeout_seconds: float
) -> tuple[dict[str, Any], list[str]]:
    deadline = time.monotonic() + timeout_seconds
    seen: list[str] = []
    final_state: dict[str, Any] = {}
    while time.monotonic() < deadline:
        payload = request_json("/api/runtime/action-state", timeout=5)
        state = payload.get("state") or {}
        if not isinstance(state, dict) or state.get("action") != expected_action:
            time.sleep(0.2)
            continue
        phase = str(state.get("phase") or "idle")
        if not seen or seen[-1] != phase:
            progress(
                f"accion={expected_action} fase={phase} mensaje={state.get('message')}"
            )
            seen.append(phase)
        final_state = state
        if phase in TERMINAL_PHASES:
            break
        time.sleep(0.2)
    else:
        fail(
            f"Timeout de {timeout_seconds:.0f}s esperando {expected_action}",
            {"phases": seen, "last_state": final_state},
        )

    if final_state.get("phase") != "completed":
        fail(f"{expected_action} no termino en completed", final_state)

    events_payload = request_json(
        f"/api/runtime/events-snapshot?last_id={baseline_event_id}", timeout=5
    )
    event_phases: list[str] = []
    action_id = final_state.get("action_id")
    for event in events_payload.get("events") or []:
        if not isinstance(event, dict):
            continue
        state = event.get("state") or {}
        if not isinstance(state, dict):
            continue
        if state.get("action") != expected_action:
            continue
        if action_id and state.get("action_id") not in {action_id, "none"}:
            continue
        phase = str(state.get("phase") or "")
        if phase and (not event_phases or event_phases[-1] != phase):
            event_phases.append(phase)
    for phase in seen:
        if phase not in event_phases:
            event_phases.append(phase)
    return final_state, event_phases


health_payload = request_json("/api/health", timeout=5)
if health_payload.get("target_mode") != "SIMULATION":
    fail("El gateway no esta en target_mode SIMULATION", health_payload)
if health_payload.get("deployment_profile") != "SIMULATION":
    fail("El gateway no esta en deployment_profile SIMULATION", health_payload)
progress("PASS: gateway confirmado en SIMULATION antes de aceptar ordenes HRI.")

inventory_payload = request_json("/api/perception/inventory", timeout=5)
inventory_before = inventory_payload.get("inventory") or {}
if not isinstance(inventory_before, dict):
    fail("Inventario inicial no estructurado", inventory_payload)
initial_detections = inventory_before.get("detections") or []
if inventory_before.get("scenario") != "lab_discovery":
    fail("El inventario inicial no pertenece a lab_discovery", inventory_before)
if inventory_before.get("available") is not True:
    fail("El inventario orbital inicial no esta disponible", inventory_before)
if not isinstance(initial_detections, list) or len(initial_detections) < 2:
    fail("El inventario orbital inicial no contiene suficientes detecciones", inventory_before)
perception_health = inventory_payload.get("health") or {}
camera = perception_health.get("camera") if isinstance(perception_health, dict) else {}
if not isinstance(camera, dict):
    fail("La evidencia de camara inicial no es estructurada", inventory_before)
if camera.get("primary") != "external_orbital":
    fail("La camara orbital no figura como fuente primaria", camera)
if camera.get("base_rotation_required") is not False:
    fail("El inventario inicial exige una rotacion de base inesperada", camera)
if (inventory_payload.get("scan_gate") or {}).get("scan_ready") is not True:
    fail("La puerta de percepcion no esta lista con inventario orbital fresco", inventory_payload)
progress(
    "PASS: inventario orbital inicial listo sin giro de la base; "
    f"detecciones={len(initial_detections)}."
)

inventory_dialogue = request_json(
    "/api/dialogue-turn",
    method="POST",
    payload={
        "text": "mira que hay",
        "session_id": f"smoke-inventory-{int(time.time())}",
        "source": "smoke_lab_discovery_hri_orbital_inventory",
    },
)
if inventory_dialogue.get("blocked") is True:
    fail("El dialogo de inventario orbital fue bloqueado sin motivo", inventory_dialogue)
if inventory_dialogue.get("candidate_action") != "perception_inventory_report":
    fail("La consulta natural de inventario no resolvio su accion", inventory_dialogue)
progress("PASS: 'mira que hay' devuelve un resumen natural del inventario orbital.")

scan_baseline = last_event_id()
scan_response = request_json(
    "/api/text-command",
    method="POST",
    payload={
        "text": "robot, explora el laboratorio",
        "auto_confirm": True,
        "allow_preempt": False,
        "source": "smoke_lab_discovery_hri_scan",
    },
    timeout=30,
)
if scan_response.get("command", {}).get("action") != "explore_environment":
    fail("La orden inicial no resolvio explore_environment", scan_response)
if not scan_response.get("outcome", {}).get("executed"):
    fail("El gateway no ejecuto el reconocimiento inicial", scan_response)
wait_for_action("explore_environment", scan_baseline, SCAN_TIMEOUT)
progress("PASS: reconocimiento inicial completo; se habilitan ordenes HRI.")

inventory_payload = request_json("/api/perception/inventory", timeout=5)
inventory = inventory_payload.get("inventory") or {}
if not isinstance(inventory, dict):
    fail("Inventario posterior al scan no estructurado", inventory_payload)
detections = inventory.get("detections") or []
if inventory.get("scenario") != "lab_discovery" or not inventory.get("available"):
    fail("El inventario activo no pertenece a lab_discovery", inventory)
if not isinstance(detections, list) or len(detections) < 2:
    fail("El scan no publico suficientes detecciones", inventory)
first_revision = str(inventory.get("updated_at") or "")
if not first_revision:
    fail("El scan inicial no publico una revision de inventario", inventory)

rescan_baseline = last_event_id()
rescan_response = request_json(
    "/api/text-command",
    method="POST",
    payload={
        "text": "robot, explora el laboratorio",
        "auto_confirm": True,
        "allow_preempt": False,
        "source": "smoke_lab_discovery_hri_rescan",
    },
    timeout=30,
)
if rescan_response.get("command", {}).get("action") != "explore_environment":
    fail("La orden de re-scan no resolvio explore_environment", rescan_response)
if not rescan_response.get("outcome", {}).get("executed"):
    fail("El gateway no ejecuto el re-scan", rescan_response)

transition_payload = request_json("/api/perception/inventory", timeout=5)
transition_inventory = transition_payload.get("inventory") or {}
if not isinstance(transition_inventory, dict):
    fail("La transicion del re-scan no publico inventario estructurado", transition_payload)
transition_revision = str(transition_inventory.get("updated_at") or "")
if not transition_revision or transition_revision == first_revision:
    fail(
        "El re-scan no publico una revision nueva",
        {
            "first_revision": first_revision,
            "transition_revision": transition_revision,
        },
    )
transition_gate = transition_payload.get("scan_gate") or {}
transition_complete = (
    transition_inventory.get("available") is True
    and bool(transition_inventory.get("detections"))
    and isinstance(transition_gate, dict)
    and transition_gate.get("scan_ready") is True
)
if not transition_complete:
    if not isinstance(transition_gate, dict) or transition_gate.get("scan_ready") is not False:
        fail("La puerta scan-first se abrio con un re-scan en curso", transition_payload)
    transition_has_evidence = (
        transition_inventory.get("available") is True
        and bool(transition_inventory.get("detections"))
    )
    transition_is_empty = (
        not transition_inventory.get("available")
        and not transition_inventory.get("detections")
    )
    if not transition_has_evidence and not transition_is_empty:
        fail("La revision en curso publico evidencia incoherente", transition_inventory)
    if transition_has_evidence:
        progress("PASS: revision nueva publicada con la puerta cerrada hasta completar el re-scan.")
    else:
        progress("PASS: revision transitoria vacia y cerrada observada durante el re-scan.")
else:
    progress("PASS: re-scan rapido publicado de forma atomica sin exponer evidencia intermedia.")

wait_for_action("explore_environment", rescan_baseline, SCAN_TIMEOUT)
rescanned_payload = request_json("/api/perception/inventory", timeout=5)
rescanned_inventory = rescanned_payload.get("inventory") or {}
if not isinstance(rescanned_inventory, dict):
    fail("El inventario posterior al re-scan no es estructurado", rescanned_payload)
rescanned_revision = str(rescanned_inventory.get("updated_at") or "")
if not rescanned_revision or rescanned_revision == first_revision:
    fail(
        "El re-scan exitoso no publico una revision nueva",
        {
            "first_revision": first_revision,
            "transition_revision": transition_revision,
            "rescanned_revision": rescanned_revision,
        },
    )
if rescanned_inventory.get("available") is not True:
    fail("El re-scan exitoso no publico inventario utilizable", rescanned_inventory)
if (rescanned_payload.get("scan_gate") or {}).get("scan_ready") is not True:
    fail("La revision nueva no reabrio la puerta scan-first", rescanned_payload)
inventory = rescanned_inventory
detections = inventory.get("detections") or []
if not isinstance(detections, list) or len(detections) < 2:
    fail("La revision nueva no contiene suficientes detecciones", inventory)
progress("PASS: re-scan completo con revision nueva; las acciones vuelven a estar permitidas.")

groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
for item in detections:
    if not isinstance(item, dict):
        continue
    if item.get("validated") is True:
        groups[str(item.get("object_class"))].append(item)
repeated = groups.get("ball", [])
if len(repeated) < 2:
    fail("La semilla del smoke no produjo dos pelotas validadas", inventory)
repeated.sort(key=lambda item: (float(item.get("distance_m", 9999)), str(item.get("object_id"))))
expected_ids = [str(item.get("object_id")) for item in repeated]
expected_object_id = expected_ids[1]
selected_inventory_item = repeated[1]
approach_goal = selected_inventory_item.get("approach_goal")
if not isinstance(approach_goal, dict) or not {"x_m", "y_m"}.issubset(approach_goal):
    fail("El objeto ordinal no contiene approach_goal navegable", selected_inventory_item)
progress(
    "PASS: inventario repetido verificado: "
    + ", ".join(expected_ids)
    + f"; la segunda debe ser {expected_object_id}."
)

session_id = f"smoke-lab-discovery-{int(time.time())}"
ambiguous = request_json(
    "/api/dialogue-turn",
    method="POST",
    payload={
        "text": "robot, acercate a la pelota",
        "session_id": session_id,
        "source": "smoke_lab_discovery_hri",
    },
)
if ambiguous.get("graph_node") != "clarifying_object":
    fail("La referencia repetida no solicito aclaracion", ambiguous)
if ambiguous.get("execution_ready") is not False:
    fail("Una referencia ambigua quedo lista para ejecutar", ambiguous)
candidate_ids = [
    str(item.get("object_id"))
    for item in ambiguous.get("ambiguity_candidates") or []
    if isinstance(item, dict)
]
if candidate_ids != expected_ids:
    fail(
        "Las opciones de aclaracion no preservan el inventario ordenado",
        {"expected": expected_ids, "actual": candidate_ids},
    )
progress("PASS: el dialogo exige aclaracion ordinal para objetos repetidos.")

runtime_log_dir = Path(os.environ["RUNTIME_LOG_DIR"])
collision_log = runtime_log_dir / "collision_monitor.log"
nav2_log = runtime_log_dir / "nav2.log"
baseline_file = Path(os.environ["NAVIGATION_LOG_BASELINE_FILE"])
collision_baseline = sum(1 for _line in collision_log.open(encoding="utf-8", errors="replace"))
nav2_baseline = sum(1 for _line in nav2_log.open(encoding="utf-8", errors="replace"))
baseline_file.write_text(
    f"{collision_baseline} {nav2_baseline}\n",
    encoding="utf-8",
)
action_baseline = last_event_id()
selected = request_json(
    "/api/dialogue-turn",
    method="POST",
    payload={
        "text": "la segunda",
        "session_id": session_id,
        "source": "smoke_lab_discovery_hri",
    },
)
selected_parameters = (selected.get("command") or {}).get("parameters") or {}
if selected.get("object_id") != expected_object_id:
    fail("La aclaracion ordinal eligio otro object_id", selected)
if selected_parameters.get("object_id") != expected_object_id:
    fail("El comando candidato perdio el object_id exacto", selected)
if selected.get("execution_ready") is not False:
    fail("La respuesta ordinal no reflejo que la accion ya fue despachada", selected)
if selected.get("formal_state") != "navigating":
    fail("La respuesta ordinal no reflejo el estado navegando", selected)
if (selected.get("active_task") or {}).get("status") != "executing":
    fail("La respuesta ordinal no reflejo la tarea activa", selected)
progress(
    f"PASS: 'la segunda' resolvio object_id={expected_object_id} y se despacho automaticamente."
)

automatic = selected.get("auto_execution") or {}
if not isinstance(automatic, dict):
    fail("La aclaracion no publico el estado de autoejecucion", selected)
if automatic.get("enabled") is not True or automatic.get("eligible") is not True:
    fail("La accion segura aclarada no quedo autorizada automaticamente", selected)
if automatic.get("dispatched") is not True:
    fail("La accion segura aclarada no se despacho automaticamente", selected)
automatic_response = automatic.get("execution") or {}
if not isinstance(automatic_response, dict):
    fail("La autoejecucion no publico una respuesta estructurada", automatic)
execution = automatic_response.get("execution") or {}
if not isinstance(execution, dict):
    fail("La autoejecucion no publico el resultado del runtime", automatic_response)
command = execution.get("command") or {}
parameters = command.get("parameters") or {}
if command.get("action") != "find_visual_target":
    fail("La seleccion perceptiva no produjo una accion navegable", automatic_response)
if parameters.get("object_id") != expected_object_id:
    fail("La ejecucion no conserva el object_id exacto", automatic_response)
if parameters.get("target_name") != expected_object_id:
    fail("El runtime no usa el object_id como target_name", automatic_response)
if parameters.get("perception_validated") is not True:
    fail("El objetivo ejecutado no quedo validado por percepcion", automatic_response)
if not execution.get("outcome", {}).get("executed"):
    fail("El runtime rechazo la accion navegable", automatic_response)
progress("PASS: la aclaracion despacho la accion segura sin confirmacion manual.")

_, navigation_phases = wait_for_action(
    "find_visual_target", action_baseline, ACTION_TIMEOUT
)
if "navigating" not in navigation_phases:
    fail(
        "La accion sobre el objeto exacto no atraveso una fase Nav2 navegable",
        {"phases": navigation_phases, "object_id": expected_object_id},
    )
progress(
    "PASS: accion navegable completa con object_id exacto; fases="
    + " -> ".join(navigation_phases)
)
PY
then
  fail "El flujo scan -> inventario -> aclaracion -> navegacion no cumplio el contrato."
fi

verify_clean_discovery_navigation
log "[6/8] Inventario orbital inicial y re-scan atomico/fail-closed verificados."
log "[7/8] Revision nueva, aclaracion ordinal y accion navegable verificadas."
log "[8/8] Solicitando parada limpia..."
stop_owned_demo || fail "No se pudo verificar la parada limpia de lab_discovery."
run_completed=1
