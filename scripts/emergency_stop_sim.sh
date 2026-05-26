#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
port="${VOICE_GATEWAY_PORT:-8000}"
cmd_vel_topic="${TFG_EMERGENCY_CMD_VEL_TOPIC:-/cmd_vel}"
zero_twist='{linear: {x: 0.0, y: 0.0, z: 0.0}, angular: {x: 0.0, y: 0.0, z: 0.0}}'
mkdir -p "$repo_root/var/voice_nav2_demo"

if [[ -f "$repo_root/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$repo_root/.env"
  set +a
fi

set +u
# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"
set -u

export ROS_DOMAIN_ID="${TFG_SIM_ROS_DOMAIN_ID:-${ROS_DOMAIN_ID:-42}}"
export ROS_LOCALHOST_ONLY="${TFG_SIM_ROS_LOCALHOST_ONLY:-${ROS_LOCALHOST_ONLY:-0}}"
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_cyclonedds_cpp}"
unset ROS2CLI_NO_DAEMON

echo "[TFG] PARADA EXTREMA"
echo "[TFG] ROS_DOMAIN_ID=$ROS_DOMAIN_ID"
echo "[TFG] RMW_IMPLEMENTATION=$RMW_IMPLEMENTATION"
echo "[TFG] Topic de frenado: $cmd_vel_topic"

http_ok=0
ros_ok=0

if command -v curl >/dev/null 2>&1; then
  if curl -fsS -X POST "http://127.0.0.1:${port}/api/emergency-stop" \
    >"$repo_root/var/voice_nav2_demo/emergency_stop_http_latest.json" 2>/dev/null; then
    echo "[PASS] Gateway recibio /api/emergency-stop."
    http_ok=1
  else
    echo "[WARN] Gateway no respondio a /api/emergency-stop; se enviara frenado ROS directo."
  fi
else
  echo "[WARN] curl no esta disponible; se omite endpoint HTTP."
fi

if command -v ros2 >/dev/null 2>&1; then
  for _ in 1 2 3 4 5; do
    if timeout --kill-after=1s 4 ros2 topic pub --once "$cmd_vel_topic" geometry_msgs/msg/Twist "$zero_twist" \
      >/dev/null 2>&1; then
      ros_ok=1
    fi
    sleep 0.08
  done
  if (( ros_ok == 1 )); then
    echo "[PASS] Se publicaron pulsos Twist cero en $cmd_vel_topic."
  else
    echo "[WARN] No se pudo publicar Twist cero; puede que ROS no este levantado."
  fi
else
  echo "[WARN] ros2 no esta en PATH; no se pudo publicar Twist cero."
fi

if (( http_ok == 1 || ros_ok == 1 )); then
  echo "[PASS] Parada extrema solicitada."
  exit 0
fi

echo "[FAIL] No se pudo contactar ni con gateway ni con ROS."
exit 1
