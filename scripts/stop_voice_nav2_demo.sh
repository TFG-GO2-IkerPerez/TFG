#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
latest_dir="$repo_root/var/voice_nav2_demo/latest"
pid_file="$latest_dir/pids.env"
compose_shutdown_timeout="${TFG_SIM_COMPOSE_SHUTDOWN_TIMEOUT:-20}"
process_shutdown_timeout="${TFG_SIM_PROCESS_SHUTDOWN_TIMEOUT:-4}"
semantic_shutdown_timeout="${TFG_SEMANTIC_SHUTDOWN_TIMEOUT:-10}"

if [[ ! "$compose_shutdown_timeout" =~ ^[1-9][0-9]*$ ]] ||
  [[ ! "$process_shutdown_timeout" =~ ^[1-9][0-9]*$ ]] ||
  [[ ! "$semantic_shutdown_timeout" =~ ^[1-9][0-9]*$ ]] ||
  ((compose_shutdown_timeout > 60 || process_shutdown_timeout > 30)) ||
  ((semantic_shutdown_timeout > 30)); then
  echo "[FAIL] Los timeouts de cierre de simulacion exceden los limites 60/30s." >&2
  exit 2
fi

echo "[TFG] Parando demo voz + Go2 visual/Nav2"

declare -A protected_pids=()
declare -A tracked_pids=()
declare -A tracked_groups=()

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
  # The process can disappear between the ownership check and this read. Let
  # cat own the open so its error redirection also covers that race.
  # shellcheck disable=SC2002  # cat avoids a redirection race if /proc exits here.
  cat "/proc/$pid/cmdline" 2>/dev/null | tr '\0' ' ' || true
}

process_has_repo_marker() {
  local pid="$1"
  [[ -r "/proc/$pid/environ" ]] || return 1
  tr '\0' '\n' <"/proc/$pid/environ" 2>/dev/null | \
    grep -Fxq "TFG_REPO_ROOT=$repo_root"
}

is_safe_owned_pid() {
  local pid="$1"
  local expected_regex="$2"
  local owner=""
  local cmdline=""
  [[ "$pid" =~ ^[0-9]+$ ]] && ((pid > 1)) || return 1
  [[ -z "${protected_pids[$pid]:-}" ]] || return 1
  [[ -r "/proc/$pid/cmdline" ]] || return 1
  owner="$(stat -c '%u' "/proc/$pid" 2>/dev/null || true)"
  [[ "$owner" == "$(id -u)" ]] || return 1
  cmdline="$(process_cmdline "$pid")"
  [[ -n "$cmdline" && "$cmdline" =~ $expected_regex ]] || return 1
  [[ "$cmdline" != *"stop_voice_nav2_demo.sh"* ]] || return 1
}

is_safe_repo_runtime_pid() {
  local pid="$1"
  local expected_regex="$2"
  is_safe_owned_pid "$pid" "$expected_regex" || return 1
  process_has_repo_marker "$pid"
}

expected_regex_for_pid_name() {
  case "$1" in
    GAZEBO_SERVER_PID) printf '%s' '(^|[ /])gzserver([ ]|$).*tfg_semantic_lab' ;;
    GAZEBO_CLIENT_PID) printf '%s' '(^|[ /])gzclient([ ]|$)' ;;
    RVIZ_PID) printf '%s' '(^|[ /])rviz2([ ]|$).*voice_nav2_sim_demo' ;;
    ROBOT_STATE_PUBLISHER_PID) printf '%s' 'robot_state_publisher|go2_visual_state_publisher|turtlebot3_state_publisher_plain' ;;
    NAV2_PID) printf '%s' 'ros2 launch nav2_bringup bringup_launch.py|nav2_bringup.*bringup_launch.py' ;;
    KEEPOUT_MASK_PID) printf '%s' 'nav2_map_server map_server.*keepout_mask_server' ;;
    FILTER_INFO_PID) printf '%s' 'nav2_map_server costmap_filter_info_server' ;;
    COLLISION_MONITOR_PID) printf '%s' 'nav2_collision_monitor collision_monitor' ;;
    FILTER_LIFECYCLE_PID) printf '%s' 'nav2_lifecycle_manager lifecycle_manager.*lifecycle_manager_filters' ;;
    HRI_PID) printf '%s' 'turtlebot_hri_adapter' ;;
    YOLO_SIM_PID) printf '%s' 'ros2 launch perception_bridge perception_bridge.launch.py.*yolo_inference|perception_bridge.launch.py.*inventory_output_topic:=/tfg/perception/yolo_inference/detections' ;;
    *) return 1 ;;
  esac
}

signal_owned_group() {
  local pid="$1"
  local signal_name="$2"
  local process_group=""
  process_group="$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d ' ' || true)"
  if [[ "$process_group" == "$pid" ]]; then
    tracked_groups["$process_group"]=1
    kill -"$signal_name" -- "-$pid" >/dev/null 2>&1 || true
    return 0
  fi
  kill -"$signal_name" "$pid" >/dev/null 2>&1 || true
}

group_has_live_owned_members() {
  local process_group="$1"
  local owner_uid=""
  owner_uid="$(id -u)"
  ps -eo pgid=,stat=,uid= 2>/dev/null | awk \
    -v target_group="$process_group" -v target_uid="$owner_uid" '
      $1 == target_group && $3 == target_uid && $2 !~ /^Z/ { found = 1 }
      END { exit(found ? 0 : 1) }
    '
}

sanitize_environment
protect_ancestor_chain

if command -v docker >/dev/null 2>&1; then
  if ! timeout --kill-after=2s "$compose_shutdown_timeout" \
    docker compose -f "$repo_root/compose/compose.yaml" --profile hw-release \
    down >/dev/null 2>&1; then
    echo "[WARN] docker compose down no respondio en ${compose_shutdown_timeout}s; continuo con limpieza local."
    cleanup_failed="yes"
  fi
else
  echo "[FAIL] Docker no esta disponible; no se pudo verificar el runtime Compose." >&2
  cleanup_failed="yes"
fi

if [[ -f "$pid_file" ]]; then
  while IFS='=' read -r name pid; do
    [[ -n "${pid:-}" ]] || continue
    expected_regex="$(expected_regex_for_pid_name "$name" 2>/dev/null || true)"
    if [[ -z "$expected_regex" ]]; then
      echo "[WARN] PID registrado con nombre no reconocido; no se senala: $name=$pid"
    elif kill -0 "$pid" >/dev/null 2>&1 && is_safe_owned_pid "$pid" "$expected_regex"; then
      echo "[TFG] Terminando $name ($pid)"
      tracked_pids["$pid"]="$expected_regex"
      signal_owned_group "$pid" TERM
    elif kill -0 "$pid" >/dev/null 2>&1; then
      echo "[WARN] PID $pid ya no coincide con $name; se conserva para evitar matar un proceso reutilizado."
    fi
  done <"$pid_file"
fi

demo_process_patterns=(
  "gzserver.*tfg_semantic_lab"
  "(^|[ /])gzclient([ ]|$)"
  "rviz2.*voice_nav2_sim_demo"
  "ros2 launch nav2_bringup bringup_launch.py.*tfg_semantic_demo"
  "go2_visual_state_publisher.launch.py|turtlebot3_state_publisher_plain.launch.py"
  "(^|[ /])robot_state_publisher([ ]|$)"
  "(^|[ /])(amcl|behavior_server|bt_navigator|collision_monitor|controller_server|lifecycle_manager|map_server|planner_server|velocity_smoother|waypoint_follower)([ ]|$)"
  "costmap_filter_info_server|keepout_mask_server|lifecycle_manager_filters"
  "turtlebot_hri_adapter.*lab_(basic|semantic|obstacles|interaction|discovery|office|stress)"
  "perception_bridge.launch.py.*yolo_inference"
  "yolo26_perception_node.*__node:=yolo_inference"
  "(^|[ /])voice_orchestrator([ ]|$)"
  "voice_nav2_sim_demo.launch.py"
)

for pattern in "${demo_process_patterns[@]}"; do
  while read -r pid; do
    [[ -n "$pid" ]] || continue
    if is_safe_repo_runtime_pid "$pid" "$pattern"; then
      tracked_pids["$pid"]="$pattern"
      signal_owned_group "$pid" TERM
    fi
  done < <(pgrep -f -- "$pattern" 2>/dev/null || true)
done

deadline=$((SECONDS + process_shutdown_timeout))
while ((SECONDS < deadline)); do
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

forced="no"
for pid in "${!tracked_pids[@]}"; do
  if kill -0 "$pid" >/dev/null 2>&1 && is_safe_owned_pid "$pid" "${tracked_pids[$pid]}"; then
    forced="yes"
    signal_owned_group "$pid" KILL
  fi
done
# Los launchers de Nav2 pueden tardar unos segundos en recolectar todos sus
# hijos despues de SIGKILL. Reutiliza el limite operativo ya validado para no
# declarar residuos mientras el grupo esta terminando de desaparecer.
group_reap_deadline=$((SECONDS + process_shutdown_timeout))
while ((SECONDS < group_reap_deadline)); do
  live_group="no"
  for process_group in "${!tracked_groups[@]}"; do
    if group_has_live_owned_members "$process_group"; then
      live_group="yes"
      break
    fi
  done
  [[ "$live_group" == "no" ]] && break
  sleep 0.1
done
for process_group in "${!tracked_groups[@]}"; do
  if group_has_live_owned_members "$process_group"; then
    cleanup_failed="yes"
    echo "[FAIL] El grupo de procesos TFG $process_group sigue vivo tras SIGKILL." >&2
  fi
done
if [[ "$forced" == "yes" ]]; then
  echo "[WARN] Se forzo el cierre de procesos Gazebo/Nav2 que no respondieron a SIGTERM."
fi
sleep 0.1
cleanup_failed="${cleanup_failed:-no}"
for pid in "${!tracked_pids[@]}"; do
  if kill -0 "$pid" >/dev/null 2>&1 && is_safe_owned_pid "$pid" "${tracked_pids[$pid]}"; then
    cleanup_failed="yes"
    echo "[FAIL] El proceso TFG PID $pid sigue vivo tras SIGKILL." >&2
  fi
done
if command -v ros2 >/dev/null 2>&1; then
  # shellcheck disable=SC1091
  source "$repo_root/scripts/lib/ros2_cli_daemon.sh"
  tfg_stop_ros2_cli_daemon
fi
if ! timeout --kill-after=2s "$semantic_shutdown_timeout" \
  "$repo_root/scripts/stop_local_semantic_model.sh"; then
  cleanup_failed="yes"
  echo "[FAIL] No se confirmo el cierre del modelo semantico local." >&2
fi
for pattern in "${demo_process_patterns[@]}"; do
  while read -r pid; do
    [[ -n "$pid" ]] || continue
    if is_safe_repo_runtime_pid "$pid" "$pattern"; then
      cleanup_failed="yes"
      echo "[FAIL] Queda runtime de simulacion gestionado: pid=$pid patron=$pattern." >&2
    fi
  done < <(pgrep -f -- "$pattern" 2>/dev/null || true)
done
if [[ "$cleanup_failed" == "yes" ]]; then
  echo "[FAIL] La demo no quedo completamente detenida." >&2
  exit 1
fi
echo "[PASS] Demo detenida"
