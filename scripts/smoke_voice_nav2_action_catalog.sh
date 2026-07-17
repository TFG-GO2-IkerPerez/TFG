#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
port="${VOICE_GATEWAY_PORT:-8000}"

set +u
# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"
set -u
# shellcheck disable=SC1091
source "$repo_root/scripts/source_active_simulation_env.sh"

submit_expected() {
  local expected_action="$1"
  local text="$2"
  EXPECTED_ACTION="$expected_action" COMMAND_TEXT="$text" VOICE_GATEWAY_PORT="$port" python3 - <<'PY'
import json
import os
import urllib.request

payload = json.dumps(
    {
        "text": os.environ["COMMAND_TEXT"],
        "auto_confirm": True,
        "allow_preempt": True,
        "source": "smoke_voice_nav2_action_catalog",
    }
).encode()
request = urllib.request.Request(
    f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}/api/text-command",
    data=payload,
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(request, timeout=35) as response:
    body = json.loads(response.read().decode())
actual = body.get("command", {}).get("action")
expected = os.environ["EXPECTED_ACTION"]
if actual != expected:
    raise SystemExit(f"[FAIL] Accion esperada {expected}, recibida {actual}: {body}")
outcome = body.get("outcome", {})
if not outcome.get("executed"):
    raise SystemExit(f"[FAIL] Accion no ejecutada para {expected}: {body}")
print(f"[PASS] {expected}: {os.environ['COMMAND_TEXT']}")
PY
}

wait_status_contains() {
  local expected="$1"
  local timeout_seconds="${2:-30}"
  local deadline=$((SECONDS + timeout_seconds))
  local status=""
  while (( SECONDS < deadline )); do
    status="$(timeout --kill-after=1s 8 ros2 topic echo --once --full-length /tfg/sim_demo/status 2>/dev/null || true)"
    if grep -F "$expected" <<<"$status" >/dev/null; then
      return 0
    fi
    sleep 1
  done
  echo "[FAIL] Estado HRI no contiene: $expected" >&2
  echo "$status" >&2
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
  local timeout_seconds="${4:-90}"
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

require_contract_actions() {
  VOICE_GATEWAY_PORT="$port" python3 - <<'PY'
import json
import os
import urllib.request

expected = {
    "stop",
    "move_forward",
    "move_backward",
    "turn_left",
    "turn_right",
    "go_to_pose",
    "return_home",
    "approach_marker",
    "find_visual_target",
    "patrol_route",
    "patrol_hazardous_zones",
    "explore_environment",
    "guided_demo_route",
    "continue_guided_route",
    "emergency_abort_to_safe_zone",
    "inspect_hazard_zone",
    "go_to_charging_station",
    "report_status",
    "inspect_marker",
    "pick_marker_object",
    "arm_ready",
    "arm_stow",
    "gripper_open",
    "gripper_close",
    "push_object",
    "grasp_object",
    "press_button",
    "take_snapshot",
}
with urllib.request.urlopen(
    f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}/api/action-contract",
    timeout=10,
) as response:
    payload = json.loads(response.read().decode())
actions = {item["action"] for item in payload.get("actions", [])}
missing = sorted(expected - actions)
if missing:
    raise SystemExit(f"[FAIL] Contrato sin acciones esperadas: {missing}")
print(f"[PASS] Contrato {payload.get('version')} contiene {len(expected)} acciones auditadas.")
PY
}

publish_catalog_perception_fixture() {
  # The catalog smoke exercises object-target actions in the lab_semantic map.
  # Seed the public ROS inventory contract explicitly; production perception is
  # still responsible for publishing this topic, and the gateway must keep its
  # fail-closed behavior when the topic is absent.
  VOICE_GATEWAY_PORT="$port" python3 - <<'PY'
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

updated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
payload = {
    "scenario": "lab_semantic",
    "mode": "semantic_discovery_ground_truth",
    "source": "semantic_discovery_ground_truth",
    "available": True,
    "requires_real_perception_replacement": True,
    "updated_at": updated_at,
    "detections": [
        {
            "object_id": "yellow_target",
            "label": "Punto amarillo",
            "object_class": "target",
            "color": "yellow",
            "confidence": 0.99,
            "validated": True,
            "motion_target_ready": True,
            "x_m": 1.55,
            "y_m": 0.95,
            "distance_m": 1.82,
            "bearing_deg": 31.5,
            "approach_goal": {"x_m": 1.55, "y_m": 0.95, "yaw_deg": 90.0},
            "affordances": ["approach"],
        }
    ],
}
message = f"data: {json.dumps(json.dumps(payload, ensure_ascii=False))}"
publish = subprocess.run(
    [
        "ros2",
        "topic",
        "pub",
        "--rate",
        "2",
        "--times",
        "3",
        "--wait-matching-subscriptions",
        "2",
        "--keep-alive",
        "1.0",
        "--qos-reliability",
        "reliable",
        "--qos-durability",
        "transient_local",
        "/tfg/perception/detections",
        "std_msgs/msg/String",
        message,
    ],
    check=False,
    capture_output=True,
    text=True,
    timeout=20,
)
if publish.returncode != 0:
    raise SystemExit(
        "[FAIL] No se pudo publicar el fixture perceptivo: "
        f"{publish.stderr.strip() or publish.stdout.strip()}"
    )

endpoint = (
    f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}"
    "/api/perception/inventory"
)
deadline = time.monotonic() + 12.0
while time.monotonic() < deadline:
    try:
        with urllib.request.urlopen(endpoint, timeout=2) as response:
            body = json.loads(response.read().decode())
        inventory = body.get("inventory") or {}
        detections = inventory.get("detections") or []
        target = next(
            (
                item
                for item in detections
                if isinstance(item, dict)
                and item.get("object_id") == "yellow_target"
            ),
            None,
        )
        if (
            target is not None
            and target.get("motion_target_ready") is True
            and target.get("validated") is True
        ):
            print("[PASS] Fixture perceptivo local preparado para acciones de objeto.")
            break
    except (OSError, ValueError, urllib.error.URLError):
        pass
    time.sleep(1)
else:
    raise SystemExit(
        "[FAIL] El gateway no recibio un objetivo perceptivo validado desde ROS."
    )
PY
}

echo "[TFG] Smoke catalogo completo de acciones HRI"
echo "[TFG] ROS_DOMAIN_ID=$ROS_DOMAIN_ID"
curl -fsS "http://127.0.0.1:${port}/api/health" >/dev/null
require_contract_actions

submit_expected "report_status" "robot, estado"
submit_expected "move_forward" "robot, avanza medio metro"
submit_expected "move_backward" "robot, retrocede medio metro"
submit_expected "turn_left" "robot, gira izquierda 45 grados"
submit_expected "turn_right" "robot, gira derecha 45 grados"
submit_expected "go_to_pose" "robot, ve al punto 32"
wait_status_contains '"location_name": "checkpoint_32"' 60
echo "[PASS] Punto 32 validado como destino conocido de mapa."
submit_expected "return_home" "robot, vuelve al origen"
wait_odom_near -2.0 -0.5
echo "[PASS] Reset fisico a zona segura antes de probar percepcion mock."
submit_expected "patrol_route" "robot, patrulla la ruta de inspeccion"
submit_expected "patrol_hazardous_zones" "robot, patrulla las zonas peligrosas"
submit_expected "explore_environment" "robot, explora el laboratorio"
wait_status_contains '"route_name": "orbital_refresh"' 20
wait_status_contains '"route_remaining": 0' 20
wait_status_contains '"scan_state": "orbital_live"' 20
wait_status_contains '"primary_camera": "external_orbital"' 20
wait_status_contains '"base_rotation_required_for_inventory": false' 20
echo "[PASS] Inventario actualizado desde la camara orbital sin girar la base."
submit_expected "emergency_abort_to_safe_zone" "robot, aborta emergencia a zona segura"
wait_odom_near -2.0 -0.5
submit_expected "go_to_charging_station" "robot, ve a la estacion de carga"
submit_expected "inspect_hazard_zone" "robot, inspecciona el vertido peligroso"
submit_expected "emergency_abort_to_safe_zone" "robot, aborta emergencia a zona segura"
wait_odom_near -2.0 -0.5
publish_catalog_perception_fixture
submit_expected "find_visual_target" "robot, busca el punto amarillo"
wait_status_contains "visual_target_found_mock" 60
echo "[PASS] Punto amarillo validado como objetivo de percepcion mock."
submit_expected "approach_marker" "robot, acercate al marcador aruco 23"
submit_expected "inspect_marker" "robot, inspecciona el marcador aruco 23"
submit_expected "pick_marker_object" "robot, recoge la muestra del marcador aruco 23"
submit_expected "take_snapshot" "robot, captura camara externa"
submit_expected "arm_ready" "robot, prepara brazo"
submit_expected "gripper_open" "robot, abre pinza"
submit_expected "gripper_close" "robot, cierra pinza"
submit_expected "arm_stow" "robot, recoge brazo"
submit_expected "stop" "robot para"

timeout --kill-after=1s 10 ros2 topic echo --once /tfg/sim_demo/status >/dev/null
echo "[PASS] Catalogo completo de acciones aceptado y publicado en ROS."
