#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
bridge_pid_file="${TFG_GO2_BRIDGE_PID_FILE:-$repo_root/var/go2_lab_safe/command_bridge.pid}"
bridge_shutdown_timeout="${TFG_GO2_BRIDGE_SHUTDOWN_TIMEOUT:-12}"
process_shutdown_timeout="${TFG_GO2_PROCESS_SHUTDOWN_TIMEOUT:-8}"
compose_shutdown_timeout="${TFG_GO2_COMPOSE_SHUTDOWN_TIMEOUT:-15}"
semantic_shutdown_timeout="${TFG_SEMANTIC_SHUTDOWN_TIMEOUT:-10}"

if [[ ! "$bridge_shutdown_timeout" =~ ^[1-9][0-9]*$ ]] ||
  [[ ! "$process_shutdown_timeout" =~ ^[1-9][0-9]*$ ]] ||
  [[ ! "$compose_shutdown_timeout" =~ ^[1-9][0-9]*$ ]] ||
  [[ ! "$semantic_shutdown_timeout" =~ ^[1-9][0-9]*$ ]] ||
  ((bridge_shutdown_timeout > 30 || process_shutdown_timeout > 30)) ||
  ((compose_shutdown_timeout > 30 || semantic_shutdown_timeout > 30)); then
  echo "[FAIL] Los timeouts de cierre Go2 deben estar en 1..30s." >&2
  exit 2
fi

declare -A protected_pids=()
declare -A tracked_pids=()
declare -A tracked_groups=()
compose_stop_failed="no"
compose_verification_unknown="no"
semantic_stop_failed="no"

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

protect_ancestor_chain() {
  local pid="$$"
  local parent=""
  while [[ "$pid" =~ ^[0-9]+$ ]] && ((pid > 1)); do
    protected_pids["$pid"]=1
    parent="$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ' || true)"
    [[ "$parent" =~ ^[0-9]+$ ]] || break
    pid="$parent"
  done
}

process_cmdline() {
  local pid="$1"
  tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null || true
}

is_safe_owned_pid() {
  local pid="$1"
  local expected_regex="$2"
  local owner=""
  local cmdline=""
  [[ "$pid" =~ ^[1-9][0-9]*$ ]] || return 1
  [[ -z "${protected_pids[$pid]:-}" ]] || return 1
  [[ -r "/proc/$pid/cmdline" ]] || return 1
  owner="$(stat -c '%u' "/proc/$pid" 2>/dev/null || true)"
  [[ "$owner" == "$(id -u)" ]] || return 1
  cmdline="$(process_cmdline "$pid")"
  [[ -n "$cmdline" && "$cmdline" =~ $expected_regex ]] || return 1
  [[ "$cmdline" != *"stop_go2_lab_safe_voice.sh"* ]] || return 1
}

signal_owned_group() {
  local pid="$1"
  local signal_name="$2"
  local process_group=""
  process_group="$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d ' ' || true)"
  if [[ "$process_group" == "$pid" ]]; then
    tracked_groups["$process_group"]=1
    kill -"$signal_name" -- "-$process_group" >/dev/null 2>&1 || true
    return
  fi
  kill -"$signal_name" "$pid" >/dev/null 2>&1 || true
}

owned_group_alive() {
  local process_group="$1"
  kill -0 -- "-$process_group" >/dev/null 2>&1
}

has_hardware_session_marker() {
  local pid="$1"
  [[ -r "/proc/$pid/environ" ]] || return 1
  tr '\0' '\n' <"/proc/$pid/environ" 2>/dev/null |
    grep -Fxq 'TFG_TARGET_MODE=HARDWARE'
}

expected_regex_for_pid_name() {
  case "$1" in
    GO2_RVIZ_PID) printf '%s' 'go2_rviz_observability\.sh|(^|[ /])rviz2([ ]|$)' ;;
    GO2_FRONT_VIDEO_RELAY_PID) printf '%s' 'go2_front_video_relay' ;;
    ORBITAL_REALSENSE_PID) printf '%s' 'orbital_realsense_adapter\.sh|rs_launch\.py|realsense2_camera_node' ;;
    ORBITAL_CALIBRATION_TF_PID) printf '%s' 'publish_orbital_calibration_tf\.py|orbital_calibration_tf_publisher' ;;
    YOLO26_PERCEPTION_PID) printf '%s' 'perception_bridge\.launch\.py|yolo26_perception_node' ;;
    *) return 1 ;;
  esac
}

track_and_terminate() {
  local label="$1"
  local pid="$2"
  local expected_regex="$3"
  if kill -0 "$pid" >/dev/null 2>&1 && is_safe_owned_pid "$pid" "$expected_regex"; then
    echo "[TFG] Terminando $label ($pid)..."
    tracked_pids["$pid"]="$expected_regex"
    signal_owned_group "$pid" TERM
  elif kill -0 "$pid" >/dev/null 2>&1; then
    echo "[WARN] PID $pid ya no coincide con $label; se conserva para evitar matar un proceso reutilizado."
  fi
}

stop_compose_service() {
  local profile="$1"
  local service="$2"
  local running=""
  if ! command -v docker >/dev/null 2>&1; then
    echo "[WARN] Docker no esta disponible; no se pudo solicitar ni verificar $service." >&2
    compose_verification_unknown="yes"
    return
  fi
  if ! timeout --kill-after=2s "$compose_shutdown_timeout" \
    docker compose -f "$repo_root/compose/compose.yaml" --profile "$profile" \
    stop "$service" >/dev/null 2>&1; then
    echo "[FAIL] Docker Compose no confirmo la parada solicitada de $service." >&2
    compose_stop_failed="yes"
    return
  fi
  if ! running="$(timeout --kill-after=2s "$compose_shutdown_timeout" \
    docker compose -f "$repo_root/compose/compose.yaml" --profile "$profile" \
    ps --status running -q "$service" 2>/dev/null)"; then
    echo "[WARN] No se pudo verificar el estado final de $service." >&2
    compose_verification_unknown="yes"
  elif [[ -n "$running" ]]; then
    echo "[FAIL] $service sigue en ejecucion tras la solicitud de parada." >&2
    compose_stop_failed="yes"
  else
    echo "[PASS] Docker Compose confirma $service sin contenedor en ejecucion."
  fi
}

sanitize_environment
protect_ancestor_chain

echo "[TFG] Parando Go2 lab safe voice..."
echo "[WARN] Este comando para procesos del host. NO es una parada fisica ni sustituye el control vendor del Go2."

bridge_stop_failed="no"
if [[ -f "$bridge_pid_file" ]]; then
  bridge_pid=""
  IFS= read -r bridge_pid <"$bridge_pid_file" || true
  if [[ ! "$bridge_pid" =~ ^[1-9][0-9]*$ ]]; then
    echo "[INFO] PID file del bridge obsoleto o invalido; se elimina: $bridge_pid_file"
    rm -f "$bridge_pid_file"
  elif ! kill -0 "$bridge_pid" 2>/dev/null; then
    echo "[INFO] El bridge gestionado ya no estaba activo (pid=$bridge_pid)."
    rm -f "$bridge_pid_file"
  else
    bridge_cmdline="$(tr '\0' ' ' <"/proc/$bridge_pid/cmdline" 2>/dev/null || true)"
    if ! kill -0 "$bridge_pid" 2>/dev/null; then
      echo "[INFO] El bridge termino antes de solicitar el cierre (pid=$bridge_pid)."
      rm -f "$bridge_pid_file"
    elif [[ "$bridge_cmdline" != *"go2_bridge.command_bridge"* ]]; then
      echo "[FAIL] El PID $bridge_pid no pertenece al command bridge; no se envia ninguna senal." >&2
      bridge_stop_failed="yes"
    else
      echo "[TFG] Solicitando cierre final del command bridge (pid=$bridge_pid)..."
      tracked_pids["$bridge_pid"]='go2_bridge\.command_bridge'
      signal_owned_group "$bridge_pid" TERM
      deadline=$((SECONDS + bridge_shutdown_timeout))
      while kill -0 "$bridge_pid" 2>/dev/null; do
        bridge_state="$(ps -o stat= -p "$bridge_pid" 2>/dev/null || true)"
        [[ "$bridge_state" == Z* ]] && break
        if (( SECONDS >= deadline )); then
          echo "[FAIL] El command bridge no termino su cierre final en ${bridge_shutdown_timeout}s." >&2
          bridge_stop_failed="yes"
          break
        fi
        sleep 0.1
      done
      if [[ "$bridge_stop_failed" == "no" ]]; then
        current_pid=""
        if [[ -f "$bridge_pid_file" ]]; then
          IFS= read -r current_pid <"$bridge_pid_file" || true
        fi
        [[ "$current_pid" != "$bridge_pid" ]] || rm -f "$bridge_pid_file"
        echo "[PASS] Command bridge cerrado tras completar su shutdown final."
      fi
    fi
  fi
else
  echo "[INFO] No hay command bridge gestionado activo."
fi

stop_compose_service voice voice-gateway-mock
stop_compose_service asr-whisper voice-gateway-whisper
stop_compose_service asr-openai voice-gateway-openai
stop_compose_service hw-release voice-gateway-hw-release

latest_file="$repo_root/var/go2_lab_safe/latest_path.txt"
if [[ -f "$latest_file" ]]; then
  latest_target="$(head -n 1 "$latest_file" 2>/dev/null || true)"
  pid_file="$latest_target/pids.env"
  if [[ -f "$pid_file" ]]; then
    while IFS='=' read -r name pid; do
      [[ "$pid" =~ ^[1-9][0-9]*$ ]] || continue
      expected_regex="$(expected_regex_for_pid_name "$name" 2>/dev/null || true)"
      if [[ -n "$expected_regex" ]]; then
        track_and_terminate "$name" "$pid" "$expected_regex"
      elif [[ -n "$name" ]]; then
        echo "[WARN] PID registrado con nombre no reconocido; no se senala: $name=$pid"
      fi
    done <"$pid_file"
  fi
fi

# Recupera un proceso no registrado solamente cuando pertenece al mismo usuario,
# coincide con un componente del laboratorio y conserva el marcador HARDWARE.
hardware_process_patterns=(
  'go2_front_video_relay'
  'orbital_realsense_adapter\.sh|rs_launch\.py|realsense2_camera_node'
  'perception_bridge\.launch\.py'
  'yolo26_perception_node'
  'go2_rviz_observability\.sh'
)
for pattern in "${hardware_process_patterns[@]}"; do
  while read -r pid; do
    [[ -n "$pid" ]] || continue
    if is_safe_owned_pid "$pid" "$pattern" && has_hardware_session_marker "$pid"; then
      track_and_terminate "residuo HARDWARE" "$pid" "$pattern"
    fi
  done < <(pgrep -f -- "$pattern" 2>/dev/null || true)
done

deadline=$((SECONDS + process_shutdown_timeout))
while (( SECONDS < deadline )); do
  still_running="no"
  for pid in "${!tracked_pids[@]}"; do
    if kill -0 "$pid" >/dev/null 2>&1 && is_safe_owned_pid "$pid" "${tracked_pids[$pid]}"; then
      still_running="yes"
      break
    fi
  done
  [[ "$still_running" == "no" ]] && break
  sleep 0.1
done

process_stop_failed="no"
for pid in "${!tracked_pids[@]}"; do
  if kill -0 "$pid" >/dev/null 2>&1 && is_safe_owned_pid "$pid" "${tracked_pids[$pid]}"; then
    echo "[WARN] El proceso Go2 PID $pid no respondio a SIGTERM; se fuerza su cierre." >&2
    signal_owned_group "$pid" KILL
  fi
done
for process_group in "${!tracked_groups[@]}"; do
  if owned_group_alive "$process_group"; then
    echo "[WARN] El grupo Go2 $process_group conserva hijos tras SIGTERM; se fuerza su cierre." >&2
    kill -KILL -- "-$process_group" >/dev/null 2>&1 || true
  fi
done
sleep 0.1
for pid in "${!tracked_pids[@]}"; do
  if kill -0 "$pid" >/dev/null 2>&1 && is_safe_owned_pid "$pid" "${tracked_pids[$pid]}"; then
    process_stop_failed="yes"
    echo "[FAIL] El proceso Go2 PID $pid sigue vivo tras SIGKILL." >&2
  fi
done

for process_group in "${!tracked_groups[@]}"; do
  if owned_group_alive "$process_group"; then
    process_stop_failed="yes"
    echo "[FAIL] El grupo de procesos Go2 $process_group sigue vivo tras SIGKILL." >&2
  fi
done

if timeout --kill-after=2s "$semantic_shutdown_timeout" \
  "$repo_root/scripts/stop_local_semantic_model.sh"; then
  echo "[PASS] Stop del modelo semantico local confirmado."
else
  echo "[WARN] No se pudo verificar el stop del modelo semantico local." >&2
  semantic_stop_failed="yes"
fi

for pattern in "${hardware_process_patterns[@]}"; do
  while read -r pid; do
    [[ -n "$pid" ]] || continue
    if is_safe_owned_pid "$pid" "$pattern" && has_hardware_session_marker "$pid"; then
      process_stop_failed="yes"
      echo "[FAIL] Queda runtime HARDWARE gestionado: pid=$pid patron=$pattern." >&2
    fi
  done < <(pgrep -f -- "$pattern" 2>/dev/null || true)
done

if [[ "$bridge_stop_failed" == "yes" || "$process_stop_failed" == "yes" || "$compose_stop_failed" == "yes" ]]; then
  echo "[FAIL] Go2 lab safe voice no confirmo la salida de todos los procesos gestionados." >&2
  exit 1
fi

if [[ "$compose_verification_unknown" == "yes" || "$semantic_stop_failed" == "yes" ]]; then
  echo "[FAIL] Se completaron las solicitudes de parada del host, pero quedan estados sin verificar." >&2
  exit 1
fi

echo "[PASS] Procesos gestionados del host verificados como detenidos."
echo "[INFO] Esto no confirma inmovilidad fisica del Go2."
