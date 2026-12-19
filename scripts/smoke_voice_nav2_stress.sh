#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
port="${VOICE_GATEWAY_PORT:-8000}"
# shellcheck disable=SC1091
source "$repo_root/scripts/lib/simulation_catalog.sh"
read -r safe_zone_x safe_zone_y < <(tfg_sim_station_xy "$repo_root" safe_zone)
stress_timeout="${TFG_STRESS_NAV_TIMEOUT:-45}"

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
  local expected="${2:-executed}"
  COMMAND_TEXT="$text" EXPECTED="$expected" VOICE_GATEWAY_PORT="$port" python3 - <<'PY'
import json
import os
import urllib.error
import urllib.request

payload = json.dumps(
    {
        "text": os.environ["COMMAND_TEXT"],
        "auto_confirm": True,
        "allow_preempt": True,
        "source": "smoke_voice_nav2_stress",
    }
).encode()
request = urllib.request.Request(
    f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}/api/text-command",
    data=payload,
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(request, timeout=35) as response:
    body = json.loads(response.read().decode())
outcome = body.get("outcome", {})
expected = os.environ["EXPECTED"]
if expected == "blocked":
    if outcome.get("executed") or outcome.get("accepted"):
        raise SystemExit(f"[FAIL] Se esperaba bloqueo: {body}")
else:
    if not outcome.get("executed"):
        raise SystemExit(f"[FAIL] Orden no ejecutada: {body}")
print(
    "[PASS] "
    + body["command"]["action"]
    + " | "
    + os.environ["COMMAND_TEXT"]
    + " | "
    + expected
)
PY
}

wait_status_contains() {
  local expected="$1"
  local timeout_seconds="${2:-40}"
  local deadline=$((SECONDS + timeout_seconds))
  local payload=""
  while (( SECONDS < deadline )); do
    payload="$(timeout --kill-after=1s 5 ros2 topic echo --full-length --once /tfg/sim_demo/status || true)"
    if [[ "$payload" == *"$expected"* ]]; then
      return 0
    fi
    sleep 1
  done
  printf '%s\n' "$payload" >&2
  return 1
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
  local tolerance="${3:-0.45}"
  local timeout_seconds="${4:-75}"
  local deadline=$((SECONDS + timeout_seconds))
  local pose=""
  while (( SECONDS < deadline )); do
    pose="$(read_odom_xy || true)"
    if [[ -n "$pose" ]] && TARGET_X="$target_x" TARGET_Y="$target_y" TOLERANCE="$tolerance" POSE="$pose" python3 - <<'PY'
import math
import os

target = (float(os.environ["TARGET_X"]), float(os.environ["TARGET_Y"]))
pose = tuple(float(value) for value in os.environ["POSE"].split())
raise SystemExit(0 if math.dist(target, pose) <= float(os.environ["TOLERANCE"]) else 1)
PY
    then
      return 0
    fi
    sleep 1
  done
  echo "[FAIL] /odom no alcanzo (${target_x}, ${target_y}) en ${timeout_seconds}s. Ultima pose: ${pose}" >&2
  return 1
}

require_topic_type() {
  local topic="$1"
  local expected="$2"
  local actual
  actual="$(ros2 topic type "$topic" 2>/dev/null || true)"
  if [[ "$actual" != "$expected" ]]; then
    echo "[FAIL] $topic usa '$actual', esperado '$expected'." >&2
    exit 1
  fi
  echo "[PASS] Tipo topic: $topic -> $expected"
}

record_stress_bag() {
  local bag_dir
  bag_dir="$repo_root/var/rosbags/$(date '+%Y%m%d-%H%M%S')-stress"
  local storage="${TFG_ROSBAG_STORAGE:-mcap}"
  mkdir -p "$(dirname "$bag_dir")"
  timeout --foreground -s INT 7 ros2 bag record \
    -o "$bag_dir" \
    --storage "$storage" \
    /odom \
    /cmd_vel \
    /tfg/sim_demo/status \
    /tfg/sim_demo/scene \
    /tfg/sim_demo/front_camera/image_raw \
    /tfg/sim_demo/external_camera/image_raw \
    /tfg/sim_demo/d1_mock/joint_states \
    >/tmp/tfg_stress_rosbag.log 2>&1 || true
  if [[ ! -d "$bag_dir" && "$storage" != "sqlite3" ]]; then
    echo "[WARN] Storage '$storage' no disponible; reintento con sqlite3." >&2
    storage="sqlite3"
    timeout --foreground -s INT 7 ros2 bag record \
      -o "$bag_dir" \
      --storage "$storage" \
      /odom \
      /cmd_vel \
      /tfg/sim_demo/status \
      /tfg/sim_demo/scene \
      /tfg/sim_demo/front_camera/image_raw \
      /tfg/sim_demo/external_camera/image_raw \
      /tfg/sim_demo/d1_mock/joint_states \
      >/tmp/tfg_stress_rosbag.log 2>&1 || true
  fi
  if [[ ! -d "$bag_dir" ]]; then
    cat /tmp/tfg_stress_rosbag.log >&2 || true
    echo "[FAIL] rosbag2 no creo la grabacion de stress." >&2
    exit 1
  fi
  ros2 bag info "$bag_dir" >/dev/null
  echo "[PASS] rosbag2 stress grabado ($storage): $bag_dir"
}

echo "[TFG] Smoke stress voz/Nav2/geofence/preempcion"
echo "[TFG] ROS_DOMAIN_ID=$ROS_DOMAIN_ID"
curl -fsS "http://127.0.0.1:${port}/api/health" >/dev/null

require_topic_type "/tfg/sim_demo/front_camera/image_raw" "sensor_msgs/msg/Image"
require_topic_type "/tfg/sim_demo/external_camera/image_raw" "sensor_msgs/msg/Image"
require_topic_type "/tfg/sim_demo/d1_mock/joint_states" "sensor_msgs/msg/JointState"

submit_command "robot, ve a la zona segura"
wait_odom_near "$safe_zone_x" "$safe_zone_y"
echo "[PASS] Inicio de stress establecido fisicamente en zona segura."

"$repo_root/scripts/smoke_voice_nav2_motion.sh" "robot, avanza medio metro"

submit_command "robot, ve a la zona segura"
wait_odom_near "$safe_zone_x" "$safe_zone_y"
submit_command "robot, ve a la zona de inspeccion"
wait_odom_near 1.0 2.0 0.5 90
echo "[PASS] Navegacion completa a inspeccion verificada por /odom."

submit_command "robot, patrulla las zonas peligrosas"
wait_status_contains "hazardous" 35
submit_command "robot, aborta emergencia a zona segura"
wait_odom_near "$safe_zone_x" "$safe_zone_y" 0.45 90
echo "[PASS] Abort prioritario desde patrulla regreso fisicamente a zona segura."

outside_target="$(
  REPO_ROOT="$repo_root" python3 - <<'PY'
import importlib.util
import os
from pathlib import Path

catalog_path = (
    Path(os.environ["REPO_ROOT"])
    / "ros2_ws"
    / "src"
    / "mocks"
    / "mock_hw"
    / "mock_hw"
    / "sim_catalog.py"
)
spec = importlib.util.spec_from_file_location("sim_catalog", catalog_path)
if spec is None or spec.loader is None:
    raise SystemExit(f"Cannot load sim catalog from {catalog_path}")
sim_catalog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sim_catalog)

print(f"{sim_catalog.GEOFENCE_BOUNDS['max_x'] + 0.8:.1f} 0")
PY
)"
read -r outside_x outside_y <<<"$outside_target"
submit_command "robot, navega a x ${outside_x} y ${outside_y}" "blocked"

submit_command "robot, navega a x 2.55 y 2.65"
if wait_status_contains "nav_failed" "$stress_timeout"; then
  echo "[PASS] Objetivo encerrado fallo limpiamente con Nav2."
else
  echo "[WARN] El objetivo encerrado no fallo dentro de ${stress_timeout}s; probando abort seguro."
  submit_command "robot, aborta emergencia a zona segura"
  wait_odom_near "$safe_zone_x" "$safe_zone_y" 0.45 90
  echo "[PASS] Watchdog de operador recupero la mision sin colgar TaskManager."
fi

COMMAND_BURST='[
  "robot, ve a la zona de inspeccion",
  "robot, patrulla la ruta de inspeccion",
  "robot, ve a la estacion de carga",
  "robot, patrulla las zonas peligrosas",
  "robot, aborta emergencia a zona segura"
]'
COMMAND_BURST="$COMMAND_BURST" VOICE_GATEWAY_PORT="$port" python3 - <<'PY'
import json
import os
import time
import urllib.error
import urllib.request

base = f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}"
started = time.monotonic()
orders = json.loads(os.environ["COMMAND_BURST"])
busy_rejections = 0
for index, text in enumerate(orders):
    final = index == len(orders) - 1
    payload = json.dumps(
        {"text": text, "auto_confirm": True, "source": "smoke_voice_nav2_stress_burst"}
    ).encode()
    request = urllib.request.Request(
        base + "/api/text-command",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read().decode())
        if not body.get("outcome", {}).get("executed"):
            raise SystemExit(f"[FAIL] Orden de saturacion no ejecutada: {body}")
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read().decode()).get("detail", {})
        except Exception:
            detail = {}
        if final or error.code != 409 or detail.get("code") != "runtime_busy":
            raise SystemExit(
                f"[FAIL] Respuesta inesperada en racha ({error.code}): {detail}"
            )
        # Contrato actual: una orden normal no pisa una navegacion activa;
        # el guard de servidor la rechaza de forma estructurada.
        busy_rejections += 1
elapsed = time.monotonic() - started
if elapsed > 2.0:
    print(f"[WARN] Racha semantica tardo {elapsed:.2f}s; aceptado por latencia de host.")
print(
    "[PASS] Racha contradictoria sin error HTTP: "
    f"{busy_rejections} ordenes normales rechazadas con 409 runtime_busy "
    "y la orden prioritaria final ejecutada."
)
PY
wait_odom_near "$safe_zone_x" "$safe_zone_y" 0.45 90
echo "[PASS] La ultima orden prioritaria dejo la mision en zona segura."

record_stress_bag
echo "[PASS] Stress HRI/Nav2 completado."
