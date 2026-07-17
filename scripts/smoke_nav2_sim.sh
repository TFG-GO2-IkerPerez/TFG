#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
headless="True"
slam_mode="False"
model="${TURTLEBOT3_MODEL:-waffle}"
timeout_seconds=""
timeout_signal="INT"
probe_timeout_seconds="${TFG_NAV2_SMOKE_PROBE_TIMEOUT:-30}"
ros_domain_id="${TFG_NAV2_SMOKE_ROS_DOMAIN_ID:-43}"
declare -a extra_args=()

usage() {
  cat <<EOF
Uso:
  ./scripts/smoke_nav2_sim.sh [--gui|--headless] [--slam|--no-slam] [--model waffle|burger|waffle_pi] [--timeout segundos] [-- <args extra>]

Ejemplos:
  ./scripts/smoke_nav2_sim.sh
  ./scripts/smoke_nav2_sim.sh --gui
  ./scripts/smoke_nav2_sim.sh --gui --slam

Notas:
  Por defecto el smoke se autolimita con TFG_NAV2_SMOKE_TIMEOUT=45.
  Usa TFG_NAV2_SMOKE_TIMEOUT=0 para dejar el launch abierto manualmente.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --gui)
      headless="False"
      shift
      ;;
    --headless)
      headless="True"
      shift
      ;;
    --model)
      [[ $# -ge 2 ]] || { echo "Falta valor para --model" >&2; exit 1; }
      model="$2"
      shift 2
      ;;
    --slam)
      slam_mode="True"
      shift
      ;;
    --no-slam)
      slam_mode="False"
      shift
      ;;
    --localhost-only)
      # Compatibilidad explicita: el smoke siempre queda aislado en loopback.
      shift
      ;;
    --no-localhost-only)
      echo "--no-localhost-only no esta permitido: este smoke Nav2 solo admite DDS local." >&2
      exit 2
      ;;
    --timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --timeout" >&2; exit 1; }
      timeout_seconds="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      extra_args+=("$@")
      break
      ;;
    *)
      extra_args+=("$1")
      shift
      ;;
  esac
done

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

if [[ -z "$timeout_seconds" ]]; then
  timeout_seconds="${TFG_NAV2_SMOKE_TIMEOUT:-45}"
fi
if [[ "$timeout_seconds" == "0" ]]; then
  timeout_seconds=""
fi
if ! [[ "$probe_timeout_seconds" =~ ^[1-9][0-9]*$ ]]; then
  echo "TFG_NAV2_SMOKE_PROBE_TIMEOUT debe ser un entero positivo." >&2
  exit 1
fi
if ! [[ "$ros_domain_id" =~ ^([0-9]|[1-9][0-9]|1[0-9]{2}|2[0-2][0-9]|23[0-2])$ ]]; then
  echo "TFG_NAV2_SMOKE_ROS_DOMAIN_ID debe estar entre 0 y 232." >&2
  exit 1
fi
if [[ -n "$timeout_seconds" ]]; then
  if ! [[ "$timeout_seconds" =~ ^[1-9][0-9]*$ ]]; then
    echo "--timeout debe ser un entero positivo o cero." >&2
    exit 1
  fi
  if (( probe_timeout_seconds + 5 > timeout_seconds )); then
    probe_timeout_seconds=$((timeout_seconds - 3))
  fi
  if (( probe_timeout_seconds < 5 )); then
    echo "--timeout debe dejar al menos cinco segundos para validar Nav2." >&2
    exit 1
  fi
fi

write_local_cyclonedds_profile() {
  local target_file="$1"
  cat >"$target_file" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<CycloneDDS xmlns="https://cdds.io/config">
  <Domain id="any">
    <General>
      <AllowMulticast>false</AllowMulticast>
    </General>
    <Discovery>
      <ParticipantIndex>auto</ParticipantIndex>
      <MaxAutoParticipantIndex>256</MaxAutoParticipantIndex>
      <Peers>
        <Peer Address="127.0.0.1" />
      </Peers>
    </Discovery>
  </Domain>
</CycloneDDS>
EOF
}

schedule_initial_pose_helper() {
  (
    sleep 8
    timeout --foreground 20 ros2 topic pub --once /initialpose geometry_msgs/msg/PoseWithCovarianceStamped \
      "{header: {frame_id: map}, pose: {pose: {position: {x: -2.0, y: -0.5, z: 0.0}, orientation: {x: 0.0, y: 0.0, z: 0.0, w: 1.0}}}}"
  ) >>"$log_file" 2>&1 || true
}

for pkg in nav2_bringup turtlebot3_gazebo turtlebot3_description gazebo_ros; do
  if ! ros2 pkg prefix "$pkg" >/dev/null 2>&1; then
    echo "Falta el paquete ROS requerido: $pkg" >&2
    echo "Ejecuta primero ./scripts/bootstrap_ubuntu_robotics_tools.sh" >&2
    exit 1
  fi
done

if [[ "$headless" == "False" && -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  echo "El modo --gui requiere una sesion grafica local en Ubuntu." >&2
  exit 1
fi

if [[ "$headless" == "False" || "$slam_mode" == "True" ]]; then
  timeout_signal="TERM"
fi

export ROS_LOCALHOST_ONLY=1
export ROS_DOMAIN_ID="$ros_domain_id"
export RMW_IMPLEMENTATION="rmw_cyclonedds_cpp"

export TURTLEBOT3_MODEL="$model"

declare -a gazebo_model_dirs=()
for candidate in /usr/share/gazebo-11/models /usr/share/gazebo-*/models /opt/ros/humble/share/turtlebot3_gazebo/models; do
  for resolved in $candidate; do
    if [[ -d "$resolved" ]]; then
      gazebo_model_dirs+=("$resolved")
    fi
  done
done

if (( ${#gazebo_model_dirs[@]} > 0 )); then
  local_gazebo_model_path="$(IFS=:; echo "${gazebo_model_dirs[*]}")"
  if [[ -n "${GAZEBO_MODEL_PATH:-}" ]]; then
    export GAZEBO_MODEL_PATH="${GAZEBO_MODEL_PATH}:$local_gazebo_model_path"
  else
    export GAZEBO_MODEL_PATH="$local_gazebo_model_path"
  fi
fi

# Evita depender de la base de modelos remota para `ground_plane`, `sun` o
# `turtlebot3_world` durante los smokes locales.
export GAZEBO_MODEL_DATABASE_URI="${GAZEBO_MODEL_DATABASE_URI:-}"

mkdir -p "$repo_root/var/nav2_logs"
timestamp="$(date '+%Y%m%d-%H%M%S')"
safe_mode="headless"
if [[ "$headless" == "False" ]]; then
  safe_mode="gui"
fi
safe_slam="noslam"
if [[ "$slam_mode" == "True" ]]; then
  safe_slam="slam"
fi
log_file="$repo_root/var/nav2_logs/${timestamp}-${safe_mode}-${safe_slam}-${model}.log"
cyclonedds_file=""
pose_helper_pid=""
probe_pid=""
nav2_launch_pid=""
nav2_process_group=""
probe_status_file="$repo_root/var/nav2_logs/${timestamp}-${safe_mode}-${safe_slam}-${model}-probe.status"

cleanup_background_jobs() {
  if [[ -n "$pose_helper_pid" ]]; then
    kill "$pose_helper_pid" >/dev/null 2>&1 || true
  fi
  if [[ -n "$probe_pid" ]]; then
    kill "$probe_pid" >/dev/null 2>&1 || true
  fi
}

cleanup_nav2_launch() {
  local deadline
  [[ -n "$nav2_process_group" ]] || return 0
  if ! kill -0 -- "-$nav2_process_group" >/dev/null 2>&1; then
    nav2_process_group=""
    return 0
  fi

  printf '[INFO] Deteniendo el grupo Nav2/Gazebo propio (%s).\n' "$nav2_process_group" >&2
  kill -TERM -- "-$nav2_process_group" >/dev/null 2>&1 || true
  deadline=$((SECONDS + 10))
  while kill -0 -- "-$nav2_process_group" >/dev/null 2>&1 && (( SECONDS < deadline )); do
    sleep 1
  done
  if kill -0 -- "-$nav2_process_group" >/dev/null 2>&1; then
    kill -KILL -- "-$nav2_process_group" >/dev/null 2>&1 || true
    sleep 1
  fi
  if kill -0 -- "-$nav2_process_group" >/dev/null 2>&1; then
    echo "[FAIL] El grupo Nav2/Gazebo propio sigue activo tras la limpieza." >&2
    return 1
  fi
  nav2_process_group=""
}

trap 'cleanup_background_jobs; cleanup_nav2_launch' EXIT

probe_nav2_runtime() {
  local deadline=$((SECONDS + probe_timeout_seconds))
  local topics nodes missing
  local -a required_topics=(/scan /odom /cmd_vel /tf /map)
  local -a required_nodes=(/planner_server /controller_server /bt_navigator)
  while (( SECONDS < deadline )); do
    topics="$(timeout 5 ros2 topic list 2>/dev/null || true)"
    nodes="$(timeout 5 ros2 node list 2>/dev/null || true)"
    missing=""
    for expected in "${required_topics[@]}"; do
      grep -Fxq "$expected" <<<"$topics" || missing+=" topic:$expected"
    done
    for expected in "${required_nodes[@]}"; do
      grep -Fxq "$expected" <<<"$nodes" || missing+=" node:$expected"
    done
    if [[ -z "$missing" ]] && timeout 12 ros2 topic echo --once \
      /scan sensor_msgs/msg/LaserScan >/dev/null 2>&1; then
      printf 'PASS topics_and_laserscan\n' >"$probe_status_file"
      printf '[PASS] Nav2 topics, lifecycle nodes and LaserScan are live.\n'
      return 0
    fi
    sleep 2
  done
  printf 'FAIL missing=%s\n' "${missing:-LaserScan message}" >"$probe_status_file"
  printf '[FAIL] Nav2 runtime probe did not become ready:%s\n' \
    "${missing:- LaserScan message missing}" >&2
  return 1
}

if pgrep -x gzserver >/dev/null 2>&1; then
  echo "Ya hay un gzserver activo; el smoke Nav2 debe ejecutarse de forma secuencial." >&2
  exit 1
fi

cyclonedds_file="$repo_root/var/nav2_logs/${timestamp}-cyclonedds-local.xml"
write_local_cyclonedds_profile "$cyclonedds_file"
export CYCLONEDDS_URI="file://$cyclonedds_file"

if [[ "$slam_mode" != "True" ]]; then
  schedule_initial_pose_helper &
  pose_helper_pid="$!"
fi

printf '[INFO] Nav2 smoke local\n'
printf '[INFO] headless=%s\n' "$headless"
printf '[INFO] slam=%s\n' "$slam_mode"
printf '[INFO] TURTLEBOT3_MODEL=%s\n' "$TURTLEBOT3_MODEL"
printf '[INFO] ROS_DOMAIN_ID=%s\n' "$ROS_DOMAIN_ID"
printf '[INFO] ROS_LOCALHOST_ONLY=%s\n' "${ROS_LOCALHOST_ONLY:-}"
printf '[INFO] RMW_IMPLEMENTATION=%s\n' "$RMW_IMPLEMENTATION"
printf '[INFO] CYCLONEDDS_URI=%s\n' "${CYCLONEDDS_URI:-}"
printf '[INFO] GAZEBO_MODEL_PATH=%s\n' "${GAZEBO_MODEL_PATH:-}"
printf '[INFO] GAZEBO_MODEL_DATABASE_URI=%s\n' "${GAZEBO_MODEL_DATABASE_URI:-}"
printf '[INFO] INITIAL_POSE_HELPER=%s\n' "${pose_helper_pid:-disabled}"
printf '[INFO] TIMEOUT_SIGNAL=%s\n' "$timeout_signal"
printf '[INFO] PROBE_TIMEOUT=%s\n' "$probe_timeout_seconds"
printf '[INFO] Log=%s\n' "$log_file"

declare -a launch_args=(
  "headless:=${headless}"
  "slam:=${slam_mode}"
)

if [[ "$headless" == "True" ]]; then
  launch_args+=(
    "use_rviz:=False"
    "use_composition:=False"
  )
fi

launch_args+=("${extra_args[@]}")

declare -a run_cmd=(ros2 launch nav2_bringup tb3_simulation_launch.py "${launch_args[@]}")
if [[ -n "$timeout_seconds" ]]; then
  run_cmd=(timeout --foreground -s "$timeout_signal" "$timeout_seconds" "${run_cmd[@]}")
fi

probe_nav2_runtime >>"$log_file" 2>&1 &
probe_pid="$!"
set +e
setsid "${run_cmd[@]}" > >(tee -a "$log_file") 2>&1 &
nav2_launch_pid="$!"
nav2_process_group="$nav2_launch_pid"
wait "$nav2_launch_pid"
rc=$?
nav2_launch_pid=""
wait "$probe_pid"
probe_rc=$?
set -e
probe_pid=""

if ! cleanup_nav2_launch; then
  exit 1
fi

if (( probe_rc != 0 )); then
  cat "$probe_status_file" >&2 || true
  exit 1
fi

case "$rc" in
  0|124|130|143)
    exit 0
    ;;
  *)
    exit "$rc"
    ;;
esac
