#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
port="${VOICE_GATEWAY_PORT:-8000}"
# shellcheck disable=SC1091
source "$repo_root/scripts/lib/simulation_catalog.sh"
read -r safe_zone_x safe_zone_y < <(tfg_sim_station_xy "$repo_root" safe_zone)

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

submit_command() {
  local text="$1"
  COMMAND_TEXT="$text" VOICE_GATEWAY_PORT="$port" python3 - <<'PY'
import json
import os
import urllib.request

payload = json.dumps(
    {
        "text": os.environ["COMMAND_TEXT"],
        "auto_confirm": True,
        "allow_preempt": True,
        "source": "smoke_voice_nav2_contract",
    }
).encode()
request = urllib.request.Request(
    f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}/api/text-command",
    data=payload,
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(request, timeout=30) as response:
    body = json.loads(response.read().decode())
outcome = body.get("outcome", {})
if not outcome.get("executed"):
    raise SystemExit(f"[FAIL] Orden no ejecutada: {body}")
print(f"[PASS] {body['command']['action']}: {os.environ['COMMAND_TEXT']}")
PY
}

require_topic_data() {
  local topic="$1"
  if ! timeout --kill-after=1s 12 ros2 topic echo --once "$topic" >/dev/null 2>&1; then
    echo "[FAIL] No se recibieron datos en $topic." >&2
    exit 1
  fi
  echo "[PASS] Topico vivo: $topic"
}

read_odom_xy() {
  timeout --kill-after=1s 12 ros2 topic echo --once /odom --field pose.pose.position |
    awk '
      /^x:/ { x=$2 }
      /^y:/ { y=$2 }
      END { if (x != "" && y != "") print x, y }
    '
}

wait_odom_near() {
  local target_x="$1"
  local target_y="$2"
  local tolerance="${3:-0.35}"
  local timeout_seconds="${4:-45}"
  local deadline=$((SECONDS + timeout_seconds))
  local pose=""
  while (( SECONDS < deadline )); do
    pose="$(read_odom_xy || true)"
    if [[ -n "$pose" ]]; then
      if TARGET_X="$target_x" TARGET_Y="$target_y" TOLERANCE="$tolerance" POSE="$pose" python3 - <<'PY'
import math
import os

target = (float(os.environ["TARGET_X"]), float(os.environ["TARGET_Y"]))
pose = tuple(float(value) for value in os.environ["POSE"].split())
tolerance = float(os.environ["TOLERANCE"])
raise SystemExit(0 if math.dist(target, pose) <= tolerance else 1)
PY
      then
        return 0
      fi
    fi
    sleep 1
  done
  echo "[FAIL] /odom no se acerco a (${target_x}, ${target_y}) en ${timeout_seconds}s. Ultima pose: ${pose}" >&2
  return 1
}

wait_status_contains() {
  local expected="$1"
  local timeout_seconds="${2:-40}"
  local deadline=$((SECONDS + timeout_seconds))
  local status_payload=""
  while (( SECONDS < deadline )); do
    status_payload="$(timeout --kill-after=1s 5 ros2 topic echo --full-length --once /tfg/sim_demo/status || true)"
    if [[ "$status_payload" == *"$expected"* ]]; then
      return 0
    fi
    sleep 1
  done
  echo "[FAIL] El estado ROS no contiene: $expected" >&2
  printf '%s\n' "$status_payload" >&2
  return 1
}

echo "[TFG] Smoke contrato HRI visual: Nav2 real + vision/brazo mock sustituible"
echo "[TFG] ROS_DOMAIN_ID=$ROS_DOMAIN_ID"
curl -fsS "http://127.0.0.1:${port}/api/health" >/dev/null

require_topic_data "/tfg/sim_demo/scene"
require_topic_data "/tfg/sim_demo/arm_mock"
require_topic_data "/tfg/sim_demo/front_camera/image_raw"
require_topic_data "/tfg/sim_demo/external_camera/image_raw"

submit_command "robot, captura camara externa"
submit_command "robot, prepara brazo"
submit_command "robot, aborta emergencia a zona segura"
wait_odom_near "$safe_zone_x" "$safe_zone_y" 0.45 60

before_pose="$(read_odom_xy)"
if [[ -z "$before_pose" ]]; then
  echo "[FAIL] /odom no publico pose inicial para validar Nav2." >&2
  exit 1
fi
nav_selection="$(
  BEFORE_POSE="$before_pose" SAFE_ZONE_X="$safe_zone_x" SAFE_ZONE_Y="$safe_zone_y" python3 - <<'PY'
import math
import os

pose = [float(value) for value in os.environ["BEFORE_POSE"].split()]
targets = [
    (
        "robot, ve a la zona de inspeccion",
        "Estacion 23 - Inspeccion critica",
        "inspeccion",
        (1.0, 2.0),
    ),
    (
        "robot, ve a la zona segura",
        "Zona Segura / Inicio",
        "zona segura",
        (float(os.environ["SAFE_ZONE_X"]), float(os.environ["SAFE_ZONE_Y"])),
    ),
]
command, status, label, _ = max(
    targets, key=lambda target: math.dist(pose, target[3])
)
print(f"{command}|{status}|{label}")
PY
)"
IFS="|" read -r nominal_command nominal_status nominal_label <<< "$nav_selection"
echo "[TFG] Objetivo nominal elegido para producir desplazamiento: $nominal_label"
submit_command "$nominal_command"
sleep 5
after_pose="$(read_odom_xy)"
if [[ -z "$after_pose" ]]; then
  echo "[FAIL] /odom no publico pose final para validar Nav2." >&2
  exit 1
fi
BEFORE_POSE="$before_pose" AFTER_POSE="$after_pose" python3 - <<'PY'
import math
import os

before = [float(value) for value in os.environ["BEFORE_POSE"].split()]
after = [float(value) for value in os.environ["AFTER_POSE"].split()]
delta = math.dist(before, after)
print(
    "[TFG] nav2 pose antes="
    f"({before[0]:.3f}, {before[1]:.3f}) "
    f"despues=({after[0]:.3f}, {after[1]:.3f}) delta={delta:.3f}"
)
if delta < 0.05:
    raise SystemExit("[FAIL] El objetivo nominal no produjo desplazamiento Nav2 medible.")
print("[PASS] Navegacion nominal visible verificada por /odom.")
PY

wait_status_contains "$nominal_status" 12
echo "[PASS] Objetivo nombrado visible en el estado ROS: $nominal_label."

# Este smoke valida contratos funcionales en condiciones reproducibles. La
# preempcion agresiva se cubre por separado en smoke_voice_nav2_stress.sh.
submit_command "robot, aborta emergencia a zona segura"
wait_odom_near "$safe_zone_x" "$safe_zone_y" 0.45 60
echo "[PASS] Reset operativo a zona segura antes de las tareas compuestas."

submit_command "robot, patrulla la ruta de inspeccion"
wait_status_contains '"route_name": "inspection"' 12
echo "[PASS] Patrulla de alto nivel convertida en objetivo Nav2."

submit_command "robot, aborta emergencia a zona segura"
wait_odom_near "$safe_zone_x" "$safe_zone_y" 0.45 60
echo "[PASS] Patrulla preemptada de forma controlada antes de la manipulacion mock."

submit_command "robot, recoge la muestra del marcador aruco 23"
wait_status_contains "pick_complete_mock" 60
echo "[PASS] Aproximacion Nav2 y recogida mock sobre ArUco completadas."

echo "[PASS] Contrato visible operativo: movimiento Nav2, camaras mock y brazo mock sustituible."
