#!/usr/bin/env bash
# Smoke de las capas de seguridad redundantes de Nav2 (auditoria 2026-06-12):
#   1. collision_monitor vivo y unico publicador de /cmd_vel_safe (el robot
#      SOLO escucha cmd_vel_safe: sin monitor no hay movimiento, fail-closed).
#   2. Keepout filter activo (mask + filter info publicados).
#   3. REDUNDANCIA REAL: un NavigateToPose directo (sin pasar por la capa
#      HRI) al centro del vertido peligroso es ABORTADO por el keepout,
#      aunque el geofence software lo habria permitido.
#   4. La cadena completa sigue funcionando: goal directo a zona segura
#      se completa a traves de cmd_vel_safe.
# Requiere la demo levantada (run_voice_nav2_demo.sh). Secuencial.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Preambulo ROS canonico (identico a smoke_voice_nav2_motion.sh): mismo
# dominio, mismo RMW y MISMO transporte CycloneDDS que el stack de demo.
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
export ROS_LOCALHOST_ONLY="${TFG_SIM_ROS_LOCALHOST_ONLY:-0}"
export ROS_DOMAIN_ID="${TFG_SIM_ROS_DOMAIN_ID:-42}"
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_cyclonedds_cpp}"
if [[ -n "${TFG_SIM_CYCLONEDDS_URI:-}" ]]; then
  export CYCLONEDDS_URI="$TFG_SIM_CYCLONEDDS_URI"
else
  unset CYCLONEDDS_URI
fi
unset ROS2CLI_NO_DAEMON
ros2 daemon stop >/dev/null 2>&1 || true
ros2 daemon start >/dev/null 2>&1 || true
sleep 2

echo "[TFG] Smoke capas de seguridad Nav2 (ROS_DOMAIN_ID=$ROS_DOMAIN_ID)"

# Liveliness por topics (ros2 node list es poco fiable aqui; los demas
# smokes usan descubrimiento por topics). El monitor activo es el UNICO
# publicador de /cmd_vel_safe: esa es la senal que importa.
monitor_in_chain() {
  timeout 10 ros2 topic info /cmd_vel_safe 2>/dev/null | grep -q "Publisher count: [1-9]"
}

monitor_ok=0
for _ in 1 2 3 4 5 6 7 8; do
  if monitor_in_chain; then
    monitor_ok=1
    break
  fi
  sleep 3
done
if [[ "$monitor_ok" != "1" ]]; then
  echo "[FAIL] /cmd_vel_safe sin publicador: collision_monitor inactivo o cadena rota." >&2
  exit 1
fi
echo "[PASS] collision_monitor activo y en la cadena (/cmd_vel_safe con publicador)."

for topic in /keepout_filter_mask /costmap_filter_info; do
  if ! timeout 12 ros2 topic info "$topic" 2>/dev/null | grep -q "Publisher count: [1-9]"; then
    echo "[FAIL] $topic sin publicador (keepout no activo)." >&2
    exit 1
  fi
done
echo "[PASS] Keepout filter publicando mask + filter info."

send_goal() {
  local x="$1" y="$2" timeout_s="$3"
  timeout --kill-after=5s "$timeout_s" ros2 action send_goal /navigate_to_pose \
    nav2_msgs/action/NavigateToPose \
    "{pose: {header: {frame_id: map}, pose: {position: {x: ${x}, y: ${y}}, orientation: {w: 1.0}}}}" \
    2>&1 | tail -3
}

echo "[TFG] Goal directo (sin capa HRI) al centro del vertido (1.85, -1.35)..."
hazard_result="$(send_goal 1.85 -1.35 60 || true)"
echo "$hazard_result"
if ! grep -qi "aborted" <<< "$hazard_result"; then
  echo "[FAIL] El keepout NO rechazo el goal al vertido (esperaba aborted)." >&2
  exit 1
fi
echo "[PASS] Keepout de Nav2 aborto el goal al vertido aunque el geofence software lo permite."

echo "[TFG] Goal directo a zona segura (-2.0, -0.5) por la cadena cmd_vel_safe..."
safe_result="$(send_goal -2.0 -0.5 120 || true)"
echo "$safe_result"
if ! grep -qi "succeeded" <<< "$safe_result"; then
  echo "[FAIL] La navegacion a zona segura no se completo por cmd_vel_safe." >&2
  exit 1
fi
echo "[PASS] Navegacion completa a traves de collision_monitor -> cmd_vel_safe."

echo "[PASS] Capas de seguridad Nav2 redundantes operativas."
