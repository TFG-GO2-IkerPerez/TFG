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
import urllib.request

base = "http://127.0.0.1:" + os.environ["VOICE_GATEWAY_PORT"]
payload = {
    "text": os.environ["COMMAND_TEXT"],
    "auto_confirm": True,
    "allow_preempt": True,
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
