#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
backend="whisper"
model="${TURTLEBOT3_MODEL:-waffle}"
open_browser="yes"
gui="yes"
port="8000"
robot_x="-2.0"
robot_y="-0.5"
robot_yaw="0.0"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/run_voice_nav2_demo.sh [--backend mock|whisper|openai] [--model waffle|burger|waffle_pi] [--headless] [--no-browser]

Arranca una demo real de simulacion:
  - Gazebo + TurtleBot3 + Nav2 + RViz2 en Ubuntu local
  - voice_orchestrator + adaptador HRI -> TurtleBot/Nav2
  - Voice Gateway en http://127.0.0.1:8000/demo

La web solo previsualiza voz/intencion y pide ejecutar; el movimiento visible ocurre en RViz/Gazebo.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --backend)
      backend="${2:?Falta backend}"
      shift 2
      ;;
    --model)
      model="${2:?Falta modelo}"
      shift 2
      ;;
    --headless)
      gui="no"
      shift
      ;;
    --no-browser)
      open_browser="no"
      shift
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

if [[ -f "$repo_root/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$repo_root/.env"
  set +a
fi

case "$backend" in
  mock)
    export VOICE_GATEWAY_TRANSCRIBER="mock"
    ;;
  whisper)
    export VOICE_GATEWAY_TRANSCRIBER="faster_whisper"
    ;;
  openai)
    export VOICE_GATEWAY_TRANSCRIBER="openai"
    if [[ -z "${OPENAI_API_KEY:-}" ]]; then
      echo "OPENAI_API_KEY no esta configurado. Edita .env o usa --backend whisper." >&2
      exit 2
    fi
    ;;
  *)
    echo "Backend no soportado: $backend" >&2
    exit 2
    ;;
esac

if [[ "$gui" == "yes" && -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  echo "No hay DISPLAY/WAYLAND_DISPLAY. Lanza este script desde el escritorio Ubuntu local." >&2
  echo "Por SSH solo puedes usar --headless, pero no veras RViz/Gazebo." >&2
  exit 1
fi

set +u
# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"
set -u

export ROS_LOCALHOST_ONLY=1
export TURTLEBOT3_MODEL="$model"
export TFG_REPO_ROOT="$repo_root"
export TFG_RELEASE_IMAGE="tfg/robot-release:local"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR=1
export VOICE_GATEWAY_ROS_SERVICE_NAME="/hri/submit_high_level_command"

robot_name="turtlebot3_${TURTLEBOT3_MODEL}"
robot_sdf="/opt/ros/humble/share/nav2_bringup/worlds/waffle.model"
if [[ "$TURTLEBOT3_MODEL" != "waffle" ]]; then
  candidate_sdf="/opt/ros/humble/share/turtlebot3_gazebo/models/turtlebot3_${TURTLEBOT3_MODEL}/model.sdf"
  if [[ -f "$candidate_sdf" ]]; then
    robot_sdf="$candidate_sdf"
  fi
fi

timestamp="$(date '+%Y%m%d-%H%M%S')"
log_dir="$repo_root/var/voice_nav2_demo/$timestamp"
latest_dir="$repo_root/var/voice_nav2_demo/latest"
mkdir -p "$log_dir" "$repo_root/var/voice_nav2_demo"
rm -rf "$latest_dir"
ln -s "$(basename "$log_dir")" "$latest_dir"
pid_file="$log_dir/pids.env"
touch "$pid_file"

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
      <MaxAutoParticipantIndex>512</MaxAutoParticipantIndex>
      <Peers>
        <Peer Address="127.0.0.1" />
      </Peers>
    </Discovery>
  </Domain>
</CycloneDDS>
EOF
}

cyclonedds_file="$log_dir/cyclonedds-local.xml"
write_local_cyclonedds_profile "$cyclonedds_file"
export CYCLONEDDS_URI="file://$cyclonedds_file"
export VOICE_GATEWAY_CYCLONEDDS_URI="file:///workspace/var/voice_nav2_demo/latest/cyclonedds-local.xml"

record_pid() {
  local name="$1"
  local pid="$2"
  printf '%s=%s\n' "$name" "$pid" >>"$pid_file"
}

wait_for_ros_service() {
  local service_name="$1"
  local timeout_seconds="${2:-120}"
  local deadline=$((SECONDS + timeout_seconds))
  while (( SECONDS < deadline )); do
    if ros2 service list | grep -Fx "$service_name" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  echo "No aparecio el servicio ROS $service_name." >&2
  return 1
}

wait_for_ros_topic_once() {
  local topic_name="$1"
  local timeout_seconds="${2:-30}"
  timeout --foreground "$timeout_seconds" ros2 topic echo --once "$topic_name" >/dev/null 2>&1
}

wait_for_cmd_vel_subscription() {
  local deadline=$((SECONDS + 45))
  while (( SECONDS < deadline )); do
    if ros2 topic info /cmd_vel 2>/dev/null | grep -Eq 'Subscription count: [1-9]'; then
      return 0
    fi
    sleep 1
  done
  echo "Gazebo no esta suscrito a /cmd_vel; el robot no recibira movimiento." >&2
  return 1
}

publish_initial_pose() {
  timeout --foreground 20 ros2 topic pub --once /initialpose geometry_msgs/msg/PoseWithCovarianceStamped \
    "{header: {frame_id: map}, pose: {pose: {position: {x: ${robot_x}, y: ${robot_y}, z: 0.0}, orientation: {w: 1.0}}}}" \
    >"$log_dir/initial_pose.log" 2>&1 || true
}

ensure_turtlebot_spawned() {
  echo "[TFG] Verificando robot simulado en Gazebo..."
  if wait_for_ros_topic_once /odom 45 && wait_for_cmd_vel_subscription; then
    echo "[PASS] TurtleBot ya publica /odom y recibe /cmd_vel."
    publish_initial_pose
    return 0
  fi

  echo "[WARN] El spawn oficial no produjo /odom; intentando respawn controlado con reintentos."
  for attempt in 1 2 3 4; do
    if wait_for_ros_topic_once /odom 5 && wait_for_cmd_vel_subscription; then
      echo "[PASS] TurtleBot quedo operativo antes del reintento $attempt."
      publish_initial_pose
      return 0
    fi

    echo "[TFG] Respawn TurtleBot intento $attempt/4..."
    ros2 run gazebo_ros spawn_entity.py \
      -entity "$robot_name" \
      -file "$robot_sdf" \
      -timeout 90 \
      -x "$robot_x" \
      -y "$robot_y" \
      -z 0.01 \
      -Y "$robot_yaw" \
      >"$log_dir/turtlebot_respawn.attempt${attempt}.log" 2>&1 || true

    if wait_for_ros_topic_once /odom 20 && wait_for_cmd_vel_subscription; then
      publish_initial_pose
      echo "[PASS] TurtleBot operativo tras respawn: /odom vivo y /cmd_vel conectado."
      return 0
    fi
    sleep 8
  done

  echo "No se pudo dejar TurtleBot operativo. Ultimos logs de respawn:" >&2
  tail -80 "$log_dir"/turtlebot_respawn.attempt*.log >&2 || true
  return 1
}

wait_http_ready() {
  local deadline=$((SECONDS + 180))
  while (( SECONDS < deadline )); do
    if curl -fsS "http://127.0.0.1:${port}/api/health" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  echo "Voice Gateway no respondio en http://127.0.0.1:${port}/api/health." >&2
  return 1
}

echo
echo "[TFG] Demo voz + TurtleBot/Nav2"
echo "[TFG] Repo: $repo_root"
echo "[TFG] Backend voz: $backend"
echo "[TFG] TurtleBot3: $TURTLEBOT3_MODEL"
echo "[TFG] Robot SDF: $robot_sdf"
echo "[TFG] Logs: $log_dir"
echo "[TFG] CYCLONEDDS_URI: $CYCLONEDDS_URI"
echo

"$repo_root/scripts/stop_voice_nav2_demo.sh" >/dev/null 2>&1 || true

cd "$repo_root/ros2_ws"
colcon build --symlink-install --packages-up-to voice_gateway bringup mock_hw
# shellcheck disable=SC1091
set +u
source "$repo_root/ros2_ws/install/setup.bash"
set -u

headless_arg="False"
rviz_arg="True"
if [[ "$gui" != "yes" ]]; then
  headless_arg="True"
  rviz_arg="False"
fi

echo "[TFG] Arrancando Gazebo/Nav2/RViz..."
ros2 launch nav2_bringup tb3_simulation_launch.py \
  headless:="$headless_arg" \
  use_rviz:="$rviz_arg" \
  slam:=False \
  use_composition:=False \
  robot_name:="$robot_name" \
  robot_sdf:="$robot_sdf" \
  >"$log_dir/nav2_gazebo_rviz.log" 2>&1 &
record_pid NAV2_PID "$!"

ensure_turtlebot_spawned

echo "[TFG] Arrancando orquestador HRI y adaptador TurtleBot..."
ros2 launch bringup voice_nav2_sim_demo.launch.py \
  command_log_path:="$repo_root/var/mock_hw/command_log.jsonl" \
  >"$log_dir/hri_adapter.log" 2>&1 &
record_pid HRI_PID "$!"

wait_for_ros_service "/hri/submit_high_level_command"

echo "[TFG] Construyendo imagen del gateway si hace falta..."
cd "$repo_root"
bash "$repo_root/scripts/build_docker_stack.sh" >"$log_dir/docker_build.log" 2>&1

echo "[TFG] Arrancando Voice Gateway en Docker host-network..."
docker compose -f "$repo_root/compose/compose.yaml" --profile hw-release up -d voice-gateway-hw-release >"$log_dir/voice_gateway_docker.log" 2>&1
wait_http_ready

echo
echo "[PASS] Demo lista"
echo "Panel voz: http://127.0.0.1:${port}/demo"
echo "Contrato:  http://127.0.0.1:${port}/api/action-contract"
echo "RViz/Gazebo: abiertos en el escritorio Ubuntu"
echo "Logs:      $log_dir"
echo "Parar:     ./scripts/stop_voice_nav2_demo.sh"

if [[ "$open_browser" == "yes" && "$gui" == "yes" ]]; then
  xdg-open "http://127.0.0.1:${port}/demo" >/dev/null 2>&1 || true
fi
