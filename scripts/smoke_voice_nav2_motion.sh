#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
command_text="${1:-robot, avanza medio metro}"
port="${VOICE_GATEWAY_PORT:-8000}"
minimum_distance="${TFG_SMOKE_MIN_DISTANCE_M:-0.40}"
maximum_distance="${TFG_SMOKE_MAX_DISTANCE_M:-0.70}"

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

read_odom_xy() {
  timeout --kill-after=1s 10 ros2 topic echo --once /odom --field pose.pose.position |
    awk '
      /^x:/ { x=$2 }
      /^y:/ { y=$2 }
      END { if (x != "" && y != "") print x, y }
    '
}

distance_reached() {
  BEFORE_POSE="$before_pose" AFTER_POSE="$after_pose" MINIMUM_DISTANCE="$minimum_distance" python3 - <<'PY'
import math
import os

before = [float(value) for value in os.environ["BEFORE_POSE"].split()]
after = [float(value) for value in os.environ["AFTER_POSE"].split()]
raise SystemExit(
    0 if math.dist(before, after) >= float(os.environ["MINIMUM_DISTANCE"]) else 1
)
PY
}

echo "[TFG] Smoke movimiento voz -> ROS -> Gazebo"
echo "[TFG] Comando: $command_text"
echo "[TFG] ROS_DOMAIN_ID=$ROS_DOMAIN_ID"
echo "[TFG] CYCLONEDDS_URI=${CYCLONEDDS_URI:-<CycloneDDS por defecto>}"

curl -fsS "http://127.0.0.1:${port}/api/health" >/dev/null

before_pose="$(read_odom_xy)"
if [[ -z "$before_pose" ]]; then
  echo "[FAIL] /odom no publico posicion inicial." >&2
  exit 1
fi

COMMAND_TEXT="$command_text" VOICE_GATEWAY_PORT="$port" python3 - <<'PY'
import json
import os
import time
import urllib.request

base = "http://127.0.0.1:" + os.environ["VOICE_GATEWAY_PORT"]


def http_json(path: str) -> dict:
    with urllib.request.urlopen(base + path, timeout=5) as response:
        return json.loads(response.read().decode())


events = http_json("/api/runtime/events-snapshot?last_id=0").get("events", [])
baseline_event_id = max(
    (int(event.get("id", 0)) for event in events),
    default=0,
)
payload = {
    "text": os.environ["COMMAND_TEXT"],
    "auto_confirm": True,
    "allow_preempt": False,
    "source": "smoke_voice_nav2_motion",
}
request = urllib.request.Request(
    base + "/api/text-command",
    data=json.dumps(payload).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(request, timeout=30) as response:
    body = json.loads(response.read().decode())
print(json.dumps(body, ensure_ascii=False, sort_keys=True))
if not body.get("outcome", {}).get("executed"):
    raise SystemExit("La orden no fue ejecutada por el gateway.")
actual_action = str(body.get("command", {}).get("action") or "")
if actual_action not in {
    "move_forward",
    "move_backward",
    "turn_left",
    "turn_right",
}:
    raise SystemExit(f"La orden no produjo una accion de movimiento: {actual_action}")

terminal = {"completed", "failed", "blocked", "canceled", "emergency_stopped"}
deadline = time.monotonic() + 60.0
cursor = baseline_event_id
action_id = None
seen = []
last_state = {}
while time.monotonic() < deadline:
    payload = http_json(f"/api/runtime/events-snapshot?last_id={cursor}")
    for event in payload.get("events", []):
        cursor = max(cursor, int(event.get("id", 0)))
        state = event.get("state", {})
        if not isinstance(state, dict) or state.get("action") != actual_action:
            continue
        phase = str(state.get("phase") or "")
        candidate_id = str(state.get("action_id") or "")
        if action_id is None:
            if phase in terminal or not candidate_id or candidate_id == "none":
                continue
            action_id = candidate_id
        if candidate_id != action_id:
            continue
        if phase and (not seen or seen[-1] != phase):
            seen.append(phase)
        last_state = state
        if phase in terminal:
            if phase != "completed":
                raise SystemExit(
                    f"Movimiento termino en fase {phase}: {state}"
                )
            if state.get("can_accept_normal_command") is True:
                print(
                    "[TFG] Movimiento completo y runtime liberado "
                    f"(action_id={action_id}, fases={seen})."
                )
                raise SystemExit(0)
    time.sleep(0.15)
raise SystemExit(
    f"Timeout esperando completed de {actual_action}. "
    f"Fases={seen} ultimo={last_state}"
)
PY

after_pose=""
deadline=$((SECONDS + 30))
while (( SECONDS < deadline )); do
  after_pose="$(read_odom_xy)"
  if [[ -n "$after_pose" ]] && distance_reached; then
    break
  fi
  sleep 1
done
if [[ -z "$after_pose" ]]; then
  echo "[FAIL] /odom no publico posicion final." >&2
  exit 1
fi

BEFORE_POSE="$before_pose" AFTER_POSE="$after_pose" MINIMUM_DISTANCE="$minimum_distance" MAXIMUM_DISTANCE="$maximum_distance" python3 - <<'PY'
import math
import os

before = [float(value) for value in os.environ["BEFORE_POSE"].split()]
after = [float(value) for value in os.environ["AFTER_POSE"].split()]
delta = math.dist(before, after)
print(
    "[TFG] odom pose antes="
    f"({before[0]:.3f}, {before[1]:.3f}) "
    f"despues=({after[0]:.3f}, {after[1]:.3f}) distancia={delta:.3f}"
)
minimum = float(os.environ["MINIMUM_DISTANCE"])
maximum = float(os.environ["MAXIMUM_DISTANCE"])
if delta < minimum:
    raise SystemExit(
        f"[FAIL] El robot no alcanzo la distancia minima esperada ({minimum:.2f} m)."
    )
if delta > maximum:
    raise SystemExit(
        f"[FAIL] El robot excedio la tolerancia de seguridad ({maximum:.2f} m)."
    )
print("[PASS] Movimiento visible verificado por /odom.")
PY
