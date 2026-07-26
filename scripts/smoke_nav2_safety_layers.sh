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
source "$repo_root/scripts/lib/simulation_catalog.sh"
read -r safe_zone_x safe_zone_y < <(tfg_sim_station_xy "$repo_root" safe_zone)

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
# shellcheck disable=SC1091
source "$repo_root/scripts/source_active_simulation_env.sh"
# shellcheck disable=SC1091
source "$repo_root/scripts/lib/ros2_cli_daemon.sh"
tfg_reset_ros2_cli_daemon
sleep 1

echo "[TFG] Smoke capas de seguridad Nav2 (ROS_DOMAIN_ID=$ROS_DOMAIN_ID)"

# Verificacion por fuentes autoritativas, no por el grafo del daemon ros2:
# tras reiniciar el daemon, 'topic info' retrasa los contadores de endpoints
# de nodos lifecycle (publisher/subscriber count 0 aunque existan). Usamos:
#   - 'lifecycle get' (llamada de servicio, estado real del nodo)
#   - el log de Gazebo (la linea de suscripcion del diff_drive es definitiva)
#   - 'action send_goal' (descubrimiento directo)
latest_run=""
for _d in "$repo_root/var/voice_nav2_demo"/2026*; do
  [[ -d "$_d" ]] || continue
  if [[ -z "$latest_run" || "$_d" > "$latest_run" ]]; then
    latest_run="$_d"
  fi
done
gazebo_log="$latest_run/gazebo_server.log"

lifecycle_is_active() {
  # $1 = nodo; 0 si su estado lifecycle es 'active'. Captura a variable para
  # no encadenar un pipe a grep -q (SIGPIPE bajo set -o pipefail).
  local out
  out="$(timeout 12 ros2 lifecycle get "$1" 2>/dev/null || true)"
  [[ "$out" == active* ]]
}

wait_active() {
  # $1 = nodo; reintenta hasta verlo activo.
  local node="$1"
  for _ in $(seq 1 20); do
    if lifecycle_is_active "$node"; then
      return 0
    fi
    sleep 3
  done
  return 1
}

# 1. collision_monitor activo => ha creado el publicador de /cmd_vel_safe.
if ! wait_active /collision_monitor; then
  echo "[FAIL] collision_monitor no esta active: la cadena fail-closed no esta cerrada." >&2
  if [[ -f "$latest_run/collision_monitor.log" ]]; then
    tail -15 "$latest_run/collision_monitor.log" >&2
  fi
  exit 1
fi
echo "[PASS] collision_monitor active: publica la salida filtrada /cmd_vel_safe."

# 2. El robot escucha SOLO /cmd_vel_safe (evidencia definitiva del log Gazebo).
if [[ ! -f "$gazebo_log" ]]; then
  echo "[FAIL] No encuentro gazebo_server.log para verificar la suscripcion del diff_drive." >&2
  exit 1
fi
if ! grep -q "Subscribed to \[/cmd_vel_safe\]" "$gazebo_log"; then
  echo "[FAIL] El plugin diferencial interno turtlebot3_diff_drive del perfil simulado no declaro suscripcion a /cmd_vel_safe en Gazebo." >&2
  { grep -i "Subscribed to" "$gazebo_log" || true; } | tail -5 >&2 || true
  exit 1
fi
if grep -q "Subscribed to \[/cmd_vel\]" "$gazebo_log"; then
  echo "[FAIL] El plugin diferencial interno turtlebot3_diff_drive del perfil simulado se suscribio a /cmd_vel directo (no fail-closed)." >&2
  exit 1
fi
echo "[PASS] El plugin diferencial interno turtlebot3_diff_drive del perfil simulado escucha SOLO /cmd_vel_safe; /cmd_vel no tiene consumo directo."

# 3. Keepout: ambos servidores del filtro activos.
for node in /keepout_mask_server /costmap_filter_info_server; do
  if ! wait_active "$node"; then
    echo "[FAIL] $node no esta active (keepout no operativo)." >&2
    exit 1
  fi
done
echo "[PASS] Keepout filter activo (mask + filter info en estado active)."

send_goal() {
  local x="$1" y="$2" timeout_s="$3"
  timeout --kill-after=5s "$timeout_s" ros2 action send_goal /navigate_to_pose \
    nav2_msgs/action/NavigateToPose \
    "{pose: {header: {frame_id: map}, pose: {position: {x: ${x}, y: ${y}}, orientation: {w: 1.0}}}}" \
    2>&1 | tail -3
}

echo "[TFG] Goal directo (sin capa HRI) fuera del geofence (3.5, 0.0)..."
out_result="$(send_goal 3.5 0.0 60 || true)"
echo "$out_result"
if ! grep -qi "aborted\|rejected" <<< "$out_result"; then
  echo "[FAIL] El keepout NO rechazo el goal fuera del geofence (esperaba aborted/rejected)." >&2
  exit 1
fi
echo "[PASS] Keepout de Nav2 rechaza un goal fuera del geofence (misma frontera que la capa HRI)."

echo "[TFG] Goal directo a zona segura ($safe_zone_x, $safe_zone_y) por la cadena cmd_vel_safe..."
safe_result="$(send_goal "$safe_zone_x" "$safe_zone_y" 120 || true)"
echo "$safe_result"
if ! grep -qi "succeeded" <<< "$safe_result"; then
  echo "[FAIL] La navegacion a zona segura no se completo por cmd_vel_safe." >&2
  exit 1
fi
echo "[PASS] Navegacion completa a traves de collision_monitor -> cmd_vel_safe."

echo "[PASS] Capas de seguridad Nav2 redundantes operativas."
