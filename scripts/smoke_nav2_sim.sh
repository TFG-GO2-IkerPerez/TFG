#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
headless="True"
slam_mode="False"
robot_profile="go2_visual"
legacy_model=""
timeout_seconds=""
probe_timeout_seconds="${TFG_NAV2_SMOKE_PROBE_TIMEOUT:-30}"
ros_domain_id="${TFG_NAV2_SMOKE_ROS_DOMAIN_ID:-43}"
declare -a extra_args=()

usage() {
  cat <<EOF
Uso:
  ./scripts/smoke_nav2_sim.sh [--robot-profile go2_visual|turtlebot_legacy] [--gui|--headless] [--slam|--no-slam] [--model waffle] [--timeout segundos] [-- <args extra Nav2>]

Ejemplos:
  ./scripts/smoke_nav2_sim.sh
  ./scripts/smoke_nav2_sim.sh --gui
  ./scripts/smoke_nav2_sim.sh --slam
  ./scripts/smoke_nav2_sim.sh --robot-profile turtlebot_legacy --model waffle

Notas:
  El perfil por defecto es go2_visual. TurtleBot solo se prueba al seleccionarlo
  de forma explicita con --robot-profile turtlebot_legacy.
  Por defecto el smoke se autolimita con TFG_NAV2_SMOKE_TIMEOUT=45.
  Usa TFG_NAV2_SMOKE_TIMEOUT=0 para dejar el runtime abierto manualmente.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --robot-profile)
      [[ $# -ge 2 ]] || { echo "Falta valor para --robot-profile" >&2; exit 2; }
      robot_profile="$2"
      shift 2
      ;;
    --gui)
      headless="False"
      shift
      ;;
    --headless)
      headless="True"
      shift
      ;;
    --model)
      [[ $# -ge 2 ]] || { echo "Falta valor para --model" >&2; exit 2; }
      legacy_model="$2"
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
      [[ $# -ge 2 ]] || { echo "Falta valor para --timeout" >&2; exit 2; }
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

case "$robot_profile" in
  go2_visual)
    if [[ -n "$legacy_model" ]]; then
      echo "--model solo se admite con --robot-profile turtlebot_legacy." >&2
      exit 2
    fi
    robot_name="tfg_go2"
    robot_display_name="Go2 visual"
    robot_sdf="$repo_root/ros2_ws/src/bringup/robot_bringup/models/tfg_go2/model.sdf"
    state_publisher_launch="go2_visual_state_publisher.launch.py"
    ;;
  turtlebot_legacy)
    model="${legacy_model:-waffle}"
    if [[ "$model" != "waffle" ]]; then
      echo "El perfil turtlebot_legacy seguro solo admite --model waffle." >&2
      exit 2
    fi
    robot_name="turtlebot3_waffle"
    robot_display_name="TurtleBot3 waffle (legado explicito)"
    robot_sdf="$repo_root/config/gazebo/waffle_tfg.model"
    state_publisher_launch="turtlebot3_state_publisher_plain.launch.py"
    ;;
  *)
    echo "Perfil de robot no soportado: $robot_profile" >&2
    echo "Disponibles: go2_visual, turtlebot_legacy" >&2
    exit 2
    ;;
esac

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
  exit 2
fi
if ! [[ "$ros_domain_id" =~ ^([0-9]|[1-9][0-9]|1[0-9]{2}|2[0-2][0-9]|23[0-2])$ ]]; then
  echo "TFG_NAV2_SMOKE_ROS_DOMAIN_ID debe estar entre 0 y 232." >&2
  exit 2
fi
if [[ -n "$timeout_seconds" ]]; then
  if ! [[ "$timeout_seconds" =~ ^[1-9][0-9]*$ ]]; then
    echo "--timeout debe ser un entero positivo o cero." >&2
    exit 2
  fi
  if (( probe_timeout_seconds + 5 > timeout_seconds )); then
    probe_timeout_seconds=$((timeout_seconds - 3))
  fi
  if (( probe_timeout_seconds < 5 )); then
    echo "--timeout debe dejar al menos cinco segundos para validar Nav2." >&2
    exit 2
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

require_ros_package() {
  local pkg="$1"
  if ! ros2 pkg prefix "$pkg" >/dev/null 2>&1; then
    echo "Falta el paquete ROS requerido para $robot_profile: $pkg" >&2
    echo "Ejecuta primero ./scripts/bootstrap_ubuntu_robotics_tools.sh" >&2
    exit 1
  fi
}

for pkg in \
  bringup gazebo_ros nav2_bringup nav2_collision_monitor nav2_lifecycle_manager \
  nav2_map_server robot_state_publisher xacro; do
  require_ros_package "$pkg"
done
if [[ "$slam_mode" == "True" ]]; then
  require_ros_package slam_toolbox
fi
if [[ "$robot_profile" == "turtlebot_legacy" ]]; then
  require_ros_package turtlebot3_description
  require_ros_package turtlebot3_gazebo
fi

for required_asset in \
  "$robot_sdf" \
  "$repo_root/config/gazebo/tfg_semantic_lab.world" \
  "$repo_root/config/nav2/nav2_params_tfg.yaml" \
  "$repo_root/config/maps/tfg_semantic_demo.yaml" \
  "$repo_root/config/maps/tfg_semantic_demo_keepout.yaml"; do
  [[ -f "$required_asset" ]] || {
    echo "Falta asset requerido de simulacion: $required_asset" >&2
    exit 1
  }
done

if [[ "$headless" == "False" && -z "${DISPLAY:-}" ]]; then
  echo "El modo --gui requiere DISPLAY X11 en una sesion grafica local Ubuntu." >&2
  exit 1
fi

export TFG_SIM_ROBOT_PROFILE="$robot_profile"
export TFG_SIM_GAZEBO_MODEL_NAME="$robot_name"
export ROS_LOCALHOST_ONLY=1
export ROS_DOMAIN_ID="$ros_domain_id"
export RMW_IMPLEMENTATION="rmw_cyclonedds_cpp"
if [[ "$robot_profile" == "turtlebot_legacy" ]]; then
  export TURTLEBOT3_MODEL="$model"
else
  unset TURTLEBOT3_MODEL
fi
export GAZEBO_MODEL_DATABASE_URI=""

declare -a gazebo_model_dirs=(
  "$repo_root/ros2_ws/src/bringup/robot_bringup/models"
)
for candidate in /usr/share/gazebo-11/models /usr/share/gazebo-*/models; do
  for resolved in $candidate; do
    [[ -d "$resolved" ]] && gazebo_model_dirs+=("$resolved")
  done
done
if [[ "$robot_profile" == "turtlebot_legacy" && -d /opt/ros/humble/share/turtlebot3_gazebo/models ]]; then
  gazebo_model_dirs+=(/opt/ros/humble/share/turtlebot3_gazebo/models)
fi
local_gazebo_model_path="$(IFS=:; echo "${gazebo_model_dirs[*]}")"
export GAZEBO_MODEL_PATH="${GAZEBO_MODEL_PATH:+${GAZEBO_MODEL_PATH}:}${local_gazebo_model_path}"

mkdir -p "$repo_root/var/nav2_logs"
timestamp="$(date '+%Y%m%d-%H%M%S')"
safe_mode="headless"
[[ "$headless" == "False" ]] && safe_mode="gui"
safe_slam="noslam"
[[ "$slam_mode" == "True" ]] && safe_slam="slam"
log_file="$repo_root/var/nav2_logs/${timestamp}-${robot_profile}-${safe_mode}-${safe_slam}.log"
probe_status_file="$repo_root/var/nav2_logs/${timestamp}-${robot_profile}-${safe_mode}-${safe_slam}-probe.status"
cyclonedds_file="$repo_root/var/nav2_logs/${timestamp}-${robot_profile}-cyclonedds-local.xml"
declare -a owned_pids=()
declare -a owned_process_groups=()
declare -a owned_names=()
pose_helper_pid=""
timeout_watchdog_pid=""

start_owned_process() {
  local name="$1"
  shift
  setsid "$@" >>"$log_file" 2>&1 &
  local pid="$!"
  owned_pids+=("$pid")
  owned_process_groups+=("$pid")
  owned_names+=("$name")
}

cleanup_background_jobs() {
  if [[ -n "$pose_helper_pid" ]]; then
    kill "$pose_helper_pid" >/dev/null 2>&1 || true
    wait "$pose_helper_pid" >/dev/null 2>&1 || true
    pose_helper_pid=""
  fi
  if [[ -n "$timeout_watchdog_pid" ]]; then
    kill "$timeout_watchdog_pid" >/dev/null 2>&1 || true
    wait "$timeout_watchdog_pid" >/dev/null 2>&1 || true
    timeout_watchdog_pid=""
  fi
}

cleanup_owned_process_groups() {
  local index process_group pid deadline cleanup_failed=0
  for ((index=${#owned_process_groups[@]} - 1; index >= 0; index--)); do
    process_group="${owned_process_groups[$index]}"
    if kill -0 -- "-$process_group" >/dev/null 2>&1; then
      printf '[INFO] Deteniendo grupo propio %s (%s).\n' \
        "${owned_names[$index]}" "$process_group" >&2
      kill -TERM -- "-$process_group" >/dev/null 2>&1 || true
    fi
  done
  deadline=$((SECONDS + 10))
  while (( SECONDS < deadline )); do
    local any_live=0
    for process_group in "${owned_process_groups[@]}"; do
      if kill -0 -- "-$process_group" >/dev/null 2>&1; then
        any_live=1
        break
      fi
    done
    (( any_live == 0 )) && break
    sleep 1
  done
  for process_group in "${owned_process_groups[@]}"; do
    if kill -0 -- "-$process_group" >/dev/null 2>&1; then
      kill -KILL -- "-$process_group" >/dev/null 2>&1 || true
    fi
  done
  for pid in "${owned_pids[@]}"; do
    wait "$pid" >/dev/null 2>&1 || true
  done
  for process_group in "${owned_process_groups[@]}"; do
    if kill -0 -- "-$process_group" >/dev/null 2>&1; then
      printf '[FAIL] El grupo propio %s sigue activo tras la limpieza.\n' "$process_group" >&2
      cleanup_failed=1
    fi
  done
  owned_pids=()
  owned_process_groups=()
  owned_names=()
  return "$cleanup_failed"
}

cleanup() {
  local rc=$?
  trap - EXIT INT TERM
  cleanup_background_jobs
  if ! cleanup_owned_process_groups; then
    rc=1
  fi
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

wait_for_ros_service() {
  local service_name="$1"
  local deadline=$((SECONDS + ${2:-40}))
  while (( SECONDS < deadline )); do
    if timeout --kill-after=1s 4 ros2 service list 2>/dev/null | grep -Fxq "$service_name"; then
      return 0
    fi
    sleep 1
  done
  echo "No aparecio el servicio ROS $service_name." >&2
  return 1
}

schedule_initial_pose_helper() {
  (
    sleep 8
    timeout --foreground 20 ros2 topic pub --once /initialpose geometry_msgs/msg/PoseWithCovarianceStamped \
      "{header: {frame_id: map}, pose: {pose: {position: {x: 0.6, y: 0.6, z: 0.0}, orientation: {w: 1.0}}}}"
  ) >>"$log_file" 2>&1 || true
}

probe_nav2_runtime() {
  local deadline=$((SECONDS + probe_timeout_seconds))
  local topics nodes safe_info collision_state missing
  local -a required_topics=(/scan /odom /cmd_vel /cmd_vel_safe /tf /map)
  local -a required_nodes=(/planner_server /controller_server /bt_navigator /collision_monitor /robot_state_publisher)
  while (( SECONDS < deadline )); do
    topics="$(timeout 5 ros2 topic list 2>/dev/null || true)"
    nodes="$(timeout 5 ros2 node list 2>/dev/null || true)"
    safe_info="$(timeout 5 ros2 topic info /cmd_vel_safe 2>/dev/null || true)"
    collision_state="$(timeout 5 ros2 lifecycle get /collision_monitor 2>/dev/null || true)"
    missing=""
    for expected in "${required_topics[@]}"; do
      grep -Fxq "$expected" <<<"$topics" || missing+=" topic:$expected"
    done
    for expected in "${required_nodes[@]}"; do
      grep -Fxq "$expected" <<<"$nodes" || missing+=" node:$expected"
    done
    grep -Eq 'Publisher count: [1-9]' <<<"$safe_info" || missing+=" publisher:/cmd_vel_safe"
    grep -Eq 'Subscription count: [1-9]' <<<"$safe_info" || missing+=" robot_subscription:/cmd_vel_safe"
    grep -Eq 'active \[3\]' <<<"$collision_state" || missing+=" lifecycle:/collision_monitor"
    if [[ -z "$missing" ]] && timeout 12 ros2 topic echo --once \
      /scan sensor_msgs/msg/LaserScan >/dev/null 2>&1; then
      printf 'PASS profile=%s topics_nodes_laserscan_safe_chain\n' "$robot_profile" >"$probe_status_file"
      printf '[PASS] %s: Nav2, LaserScan y /cmd_vel_safe estan vivos.\n' "$robot_display_name"
      return 0
    fi
    sleep 2
  done
  printf 'FAIL profile=%s missing=%s\n' "$robot_profile" "${missing:-LaserScan message}" >"$probe_status_file"
  printf '[FAIL] El runtime Nav2 no quedo listo:%s\n' \
    "${missing:- LaserScan message missing}" >&2
  return 1
}

probe_simulated_motion() {
  TFG_NAV2_SMOKE_ROBOT_NAME="$robot_name" python3 - <<'PY'
from __future__ import annotations

import math
import os
import time

import rclpy
from gazebo_msgs.srv import GetEntityState
from geometry_msgs.msg import Twist
from rclpy.node import Node


robot_name = os.environ["TFG_NAV2_SMOKE_ROBOT_NAME"]
rclpy.init()
node = Node("tfg_nav2_smoke_motion_probe")
client = node.create_client(GetEntityState, "/tfg/sim/get_entity_state")
publisher = node.create_publisher(Twist, "/cmd_vel", 10)


def pose() -> tuple[float, float]:
    request = GetEntityState.Request()
    request.name = robot_name
    request.reference_frame = "world"
    future = client.call_async(request)
    rclpy.spin_until_future_complete(node, future, timeout_sec=5.0)
    response = future.result()
    if response is None or not response.success:
        raise RuntimeError(f"Gazebo no devolvio una pose valida para {robot_name}")
    return float(response.state.pose.position.x), float(response.state.pose.position.y)


try:
    if not client.wait_for_service(timeout_sec=10.0):
        raise RuntimeError("/tfg/sim/get_entity_state no esta disponible")
    before = pose()
    command = Twist()
    command.linear.x = 0.15
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        publisher.publish(command)
        rclpy.spin_once(node, timeout_sec=0.05)
    stop = Twist()
    for _ in range(5):
        publisher.publish(stop)
        rclpy.spin_once(node, timeout_sec=0.05)
    after = pose()
    distance = math.hypot(after[0] - before[0], after[1] - before[1])
    if not math.isfinite(distance) or distance < 0.05:
        raise RuntimeError(
            f"la base no se desplazo fisicamente: {before} -> {after} ({distance:.4f} m)"
        )
    print(
        f"[PASS] {robot_name}: /cmd_vel -> /cmd_vel_safe produjo "
        f"{distance:.3f} m medidos por GetEntityState."
    )
finally:
    publisher.publish(Twist())
    node.destroy_node()
    rclpy.shutdown()
PY
}

if pgrep -x gzserver >/dev/null 2>&1; then
  echo "Ya hay un gzserver activo; el smoke Nav2 debe ejecutarse de forma secuencial." >&2
  exit 1
fi

write_local_cyclonedds_profile "$cyclonedds_file"
export CYCLONEDDS_URI="file://$cyclonedds_file"

printf '[INFO] Nav2 smoke local\n'
printf '[INFO] ROBOT_PROFILE=%s\n' "$robot_profile"
printf '[INFO] ROBOT_SDF=%s\n' "$robot_sdf"
printf '[INFO] headless=%s slam=%s\n' "$headless" "$slam_mode"
printf '[INFO] ROS_DOMAIN_ID=%s ROS_LOCALHOST_ONLY=%s\n' "$ROS_DOMAIN_ID" "$ROS_LOCALHOST_ONLY"
printf '[INFO] RMW_IMPLEMENTATION=%s\n' "$RMW_IMPLEMENTATION"
printf '[INFO] CYCLONEDDS_URI=%s\n' "$CYCLONEDDS_URI"
printf '[INFO] Log=%s\n' "$log_file"

if [[ -n "$timeout_seconds" ]]; then
  (
    sleep "$timeout_seconds"
    printf '[FAIL] Timeout global del smoke Nav2 (%ss).\n' "$timeout_seconds" >&2
    kill -TERM "$$"
  ) &
  timeout_watchdog_pid="$!"
fi

start_owned_process gazebo_server \
  gzserver --verbose -s libgazebo_ros_init.so -s libgazebo_ros_factory.so \
  "$repo_root/config/gazebo/tfg_semantic_lab.world"
wait_for_ros_service /spawn_entity 40

start_owned_process robot_state_publisher \
  ros2 launch bringup "$state_publisher_launch" use_sim_time:=true

if ! timeout --foreground 45 ros2 run gazebo_ros spawn_entity.py \
  -entity "$robot_name" -file "$robot_sdf" -timeout 35 \
  -x 0.6 -y 0.6 -z 0.01 >>"$log_file" 2>&1; then
  echo "Gazebo no pudo insertar $robot_display_name." >&2
  exit 1
fi

declare -a nav2_args=(
  "map:=$repo_root/config/maps/tfg_semantic_demo.yaml"
  "params_file:=$repo_root/config/nav2/nav2_params_tfg.yaml"
  "use_sim_time:=true"
  "autostart:=true"
  "use_composition:=False"
  "slam:=$slam_mode"
)
nav2_args+=("${extra_args[@]}")
start_owned_process nav2 \
  ros2 launch nav2_bringup bringup_launch.py "${nav2_args[@]}"

start_owned_process keepout_mask \
  ros2 run nav2_map_server map_server --ros-args -r __node:=keepout_mask_server \
  -p use_sim_time:=true \
  -p yaml_filename:="$repo_root/config/maps/tfg_semantic_demo_keepout.yaml" \
  -p topic_name:=/keepout_filter_mask -p frame_id:=map
start_owned_process costmap_filter_info \
  ros2 run nav2_map_server costmap_filter_info_server --ros-args \
  -r __node:=costmap_filter_info_server -p use_sim_time:=true -p type:=0 \
  -p filter_info_topic:=/costmap_filter_info -p mask_topic:=/keepout_filter_mask \
  -p base:=0.0 -p multiplier:=1.0
start_owned_process collision_monitor \
  ros2 run nav2_collision_monitor collision_monitor --ros-args \
  --params-file "$repo_root/config/nav2/collision_monitor_tfg.yaml" \
  -p use_sim_time:=true
start_owned_process filters_lifecycle \
  ros2 run nav2_lifecycle_manager lifecycle_manager --ros-args \
  -r __node:=lifecycle_manager_filters -p use_sim_time:=true -p autostart:=true \
  -p bond_timeout:=0.0 \
  -p "node_names:=['keepout_mask_server','costmap_filter_info_server','collision_monitor']"

if [[ "$headless" == "False" ]]; then
  start_owned_process gazebo_client gzclient
fi
if [[ "$slam_mode" != "True" ]]; then
  schedule_initial_pose_helper &
  pose_helper_pid="$!"
fi

if ! probe_nav2_runtime; then
  cat "$probe_status_file" >&2 || true
  tail -n 120 "$log_file" >&2 || true
  exit 1
fi
if ! probe_simulated_motion; then
  printf '[FAIL] La cadena segura existe, pero no produjo locomocion fisica en Gazebo.\n' >&2
  tail -n 120 "$log_file" >&2 || true
  exit 1
fi

if [[ -z "$timeout_seconds" ]]; then
  printf '[INFO] Runtime abierto; Ctrl+C para cerrar los grupos propios.\n'
  wait "${owned_pids[0]}"
fi

exit 0
