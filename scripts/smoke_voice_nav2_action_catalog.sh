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

submit_expected() {
  local expected_action="$1"
  local text="$2"
  local wait_policy="${3:-none}"
  local completion_timeout="${4:-120}"
  local allow_preempt="${5:-0}"
  EXPECTED_ACTION="$expected_action" \
    COMMAND_TEXT="$text" \
    VOICE_GATEWAY_PORT="$port" \
    WAIT_POLICY="$wait_policy" \
    COMPLETION_TIMEOUT="$completion_timeout" \
    ALLOW_PREEMPT="$allow_preempt" \
    python3 - <<'PY'
import json
import os
import time
import urllib.request

base = f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}"


def http_json(path: str) -> dict:
    with urllib.request.urlopen(base + path, timeout=5) as response:
        return json.loads(response.read().decode())


def last_event_id() -> int:
    payload = http_json("/api/runtime/events-snapshot?last_id=0")
    return max(
        (int(event.get("id", 0)) for event in payload.get("events", [])),
        default=0,
    )


def wait_for_action(
    expected: str,
    baseline: int,
    timeout_seconds: float,
    policy: str,
) -> None:
    if policy not in {"started", "completed"}:
        raise SystemExit(f"[FAIL] Politica de espera desconocida: {policy}")
    terminal = {"completed", "failed", "blocked", "canceled", "emergency_stopped"}
    deadline = time.monotonic() + timeout_seconds
    cursor = baseline
    action_id = None
    seen: list[str] = []
    last_state: dict = {}
    while time.monotonic() < deadline:
        payload = http_json(f"/api/runtime/events-snapshot?last_id={cursor}")
        for event in payload.get("events", []):
            cursor = max(cursor, int(event.get("id", 0)))
            state = event.get("state", {})
            if not isinstance(state, dict) or state.get("action") != expected:
                continue
            phase = str(state.get("phase") or "")
            candidate_id = str(state.get("action_id") or "")
            if action_id is None:
                # baseline points at the last event before submission, so a
                # matching event after the cursor is fresh. Synchronous
                # actions may publish only their terminal state.
                if not candidate_id or candidate_id == "none":
                    continue
                action_id = candidate_id
            if candidate_id != action_id:
                continue
            if phase and (not seen or seen[-1] != phase):
                seen.append(phase)
            last_state = state
            if policy == "started" and phase not in terminal:
                print(
                    f"[PASS] {expected} inicio con action_id={action_id} "
                    f"(fase={phase})."
                )
                return
            if phase in terminal:
                if phase != "completed":
                    raise SystemExit(
                        f"[FAIL] {expected} termino en {phase}: {state}"
                    )
                if state.get("can_accept_normal_command") is not True:
                    continue
                print(
                    f"[PASS] {expected} alcanzo completed y libero el runtime "
                    f"(action_id={action_id}, fases={seen})."
                )
                return
        time.sleep(0.15)
    raise SystemExit(
        f"[FAIL] Timeout esperando completed de {expected}. "
        f"Fases={seen} ultimo={last_state}"
    )


baseline_event_id = last_event_id()
payload = json.dumps(
    {
        "text": os.environ["COMMAND_TEXT"],
        "auto_confirm": True,
        "allow_preempt": os.environ["ALLOW_PREEMPT"] == "1",
        "source": "smoke_voice_nav2_action_catalog",
    }
).encode()
request = urllib.request.Request(
    base + "/api/text-command",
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
if os.environ["WAIT_POLICY"] != "none":
    wait_for_action(
        expected,
        baseline_event_id,
        float(os.environ["COMPLETION_TIMEOUT"]),
        os.environ["WAIT_POLICY"],
    )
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

require_catalog_perception_object() {
  # The running simulation adapter is the single authoritative publisher for
  # this smoke. Do not race it with a second transient publisher: wait until the
  # gateway exposes the motion-ready object produced by the orbital camera.
  VOICE_GATEWAY_PORT="$port" python3 - <<'PY'
import json
import os
import time
import urllib.error
import urllib.request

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
                and item.get("object_class") == "ball"
                and item.get("color") == "orange"
            ),
            None,
        )
        if (
            target is not None
            and target.get("motion_target_ready") is True
            and target.get("validated") is True
            and inventory.get("source")
            == "simulated_orbital_camera_ground_truth"
        ):
            print(
                "[PASS] Inventario orbital autoritativo preparado para acciones "
                "de objeto."
            )
            break
    except (OSError, ValueError, urllib.error.URLError):
        pass
    time.sleep(1)
else:
    raise SystemExit(
        "[FAIL] El gateway no recibio la pelota naranja autoritativa desde ROS."
    )
PY
}

echo "[TFG] Smoke catalogo completo de acciones HRI"
echo "[TFG] ROS_DOMAIN_ID=$ROS_DOMAIN_ID"
curl -fsS "http://127.0.0.1:${port}/api/health" >/dev/null
require_contract_actions

submit_expected "return_home" "robot, vuelve al origen" completed 120
wait_odom_near "$safe_zone_x" "$safe_zone_y" 0.45 120
echo "[PASS] Catalogo iniciado desde la zona segura canonica."
submit_expected "report_status" "robot, estado"
submit_expected "move_forward" "robot, avanza medio metro" completed 60
submit_expected "move_backward" "robot, retrocede medio metro" completed 60
submit_expected "turn_left" "robot, gira izquierda 45 grados" completed 60
submit_expected "turn_right" "robot, gira derecha 45 grados" completed 60
submit_expected "go_to_pose" "robot, ve al punto 32" completed 120
wait_status_contains 'Punto 32 - Checkpoint conocido' 60
echo "[PASS] Punto 32 validado como destino conocido de mapa."
submit_expected "return_home" "robot, vuelve al origen" completed 120
wait_odom_near "$safe_zone_x" "$safe_zone_y"
echo "[PASS] Reset fisico a zona segura antes de probar percepcion mock."
submit_expected "patrol_route" "robot, patrulla la ruta de inspeccion" started 30
submit_expected \
  "patrol_hazardous_zones" \
  "robot, patrulla las zonas peligrosas" \
  started 30 1
submit_expected "explore_environment" "robot, explora el laboratorio" started 30 1
wait_status_contains '"route_name": "exploration"' 20
wait_status_contains '"scan_state": "orbital_live"' 20
wait_status_contains '"primary_camera": "external_orbital"' 20
wait_status_contains '"base_rotation_required_for_inventory": false' 20
echo "[PASS] Exploracion real iniciada con inventario orbital."
submit_expected \
  "emergency_abort_to_safe_zone" \
  "robot, aborta emergencia a zona segura" \
  completed 120 1
wait_odom_near "$safe_zone_x" "$safe_zone_y"
submit_expected \
  "go_to_charging_station" \
  "robot, ve a la estacion de carga" \
  completed 120
submit_expected \
  "inspect_hazard_zone" \
  "robot, inspecciona el vertido peligroso" \
  completed 120
submit_expected \
  "emergency_abort_to_safe_zone" \
  "robot, aborta emergencia a zona segura" \
  completed 120 1
wait_odom_near "$safe_zone_x" "$safe_zone_y"
require_catalog_perception_object
submit_expected \
  "find_visual_target" \
  "robot, busca la pelota naranja" \
  completed 120
wait_status_contains "visual_target_found_mock" 60
echo "[PASS] Pelota naranja validada como objetivo de percepcion orbital."
submit_expected \
  "approach_marker" \
  "robot, acercate al marcador aruco 23" \
  completed 120
submit_expected \
  "inspect_marker" \
  "robot, inspecciona el marcador aruco 23" \
  completed 120
submit_expected \
  "pick_marker_object" \
  "robot, recoge la muestra del marcador aruco 23" \
  completed 120
wait_status_contains '"held_object": "sample_23"' 90
submit_expected "take_snapshot" "robot, captura camara externa" completed 60
submit_expected "arm_ready" "robot, prepara brazo" completed 60
submit_expected "gripper_open" "robot, abre pinza" completed 60
wait_status_contains '"held_object": null' 45
submit_expected "gripper_close" "robot, cierra pinza" completed 60
submit_expected "arm_stow" "robot, recoge brazo" completed 60
submit_expected "stop" "robot para" none 30 1
submit_expected "return_home" "robot, vuelve a casa" completed 120
wait_odom_near "$safe_zone_x" "$safe_zone_y" 0.45 120
wait_status_contains '"held_object": null' 15

timeout --kill-after=1s 10 ros2 topic echo --once /tfg/sim_demo/status >/dev/null
echo "[PASS] Catalogo completo y escenario restablecido en zona segura."
