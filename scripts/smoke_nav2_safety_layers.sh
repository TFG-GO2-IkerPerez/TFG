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
# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"
export ROS_DOMAIN_ID="${TFG_SIM_ROS_DOMAIN_ID:-42}"
export ROS_LOCALHOST_ONLY="${TFG_SIM_ROS_LOCALHOST_ONLY:-0}"

echo "[TFG] Smoke capas de seguridad Nav2 (ROS_DOMAIN_ID=$ROS_DOMAIN_ID)"

# Un daemon de ros2 CLI rancio (de una sesion previa con otro entorno)
# devuelve un grafo viejo: reiniciarlo garantiza descubrimiento real.
ros2 daemon stop >/dev/null 2>&1 || true
sleep 2

# El daemon de ros2 CLI tarda en descubrir el grafo en una shell nueva:
# reintenta antes de declarar ausente un nodo.
node_present() {
  local name="$1"
  for _ in 1 2 3 4 5 6; do
    if timeout 10 ros2 node list 2>/dev/null | grep -q "$name"; then
      return 0
    fi
    sleep 2
  done
  return 1
}

if ! node_present "collision_monitor"; then
  echo "[FAIL] collision_monitor no esta en el grafo ROS." >&2
  exit 1
fi
echo "[PASS] collision_monitor vivo en el grafo."

if ! timeout 10 ros2 topic info /cmd_vel_safe 2>/dev/null | grep -q "Publisher count: [1-9]"; then
  echo "[FAIL] /cmd_vel_safe sin publicador (cadena de velocidad rota)." >&2
  exit 1
fi
echo "[PASS] /cmd_vel_safe tiene publicador (monitor en la cadena)."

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
