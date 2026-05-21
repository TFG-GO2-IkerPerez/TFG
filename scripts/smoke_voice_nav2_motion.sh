#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
command_text="${1:-robot, avanza medio metro}"
port="${VOICE_GATEWAY_PORT:-8000}"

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

export ROS_LOCALHOST_ONLY=1
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_cyclonedds_cpp}"
if [[ -z "${CYCLONEDDS_URI:-}" && -f "$repo_root/var/voice_nav2_demo/latest/cyclonedds-local.xml" ]]; then
  export CYCLONEDDS_URI="file://$repo_root/var/voice_nav2_demo/latest/cyclonedds-local.xml"
fi

read_odom_x() {
  timeout --foreground 10 ros2 topic echo --once /odom |
    awk '
      /position:/ { in_position=1; next }
      in_position && /^[[:space:]]*x:/ { print $2; exit }
    '
}

echo "[TFG] Smoke movimiento voz -> ROS -> Gazebo"
echo "[TFG] Comando: $command_text"
echo "[TFG] CYCLONEDDS_URI=${CYCLONEDDS_URI:-<unset>}"

curl -fsS "http://127.0.0.1:${port}/api/health" >/dev/null

before_x="$(read_odom_x)"
if [[ -z "$before_x" ]]; then
  echo "[FAIL] /odom no publico posicion inicial." >&2
  exit 1
fi

COMMAND_TEXT="$command_text" python3 - <<'PY'
import json
import os
import urllib.request

base = "http://127.0.0.1:8000"
payload = {
    "text": os.environ["COMMAND_TEXT"],
    "auto_confirm": True,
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

sleep 5
after_x="$(read_odom_x)"
if [[ -z "$after_x" ]]; then
  echo "[FAIL] /odom no publico posicion final." >&2
  exit 1
fi

BEFORE_X="$before_x" AFTER_X="$after_x" python3 - <<'PY'
import os

before = float(os.environ["BEFORE_X"])
after = float(os.environ["AFTER_X"])
delta = after - before
print(f"[TFG] odom.x antes={before:.3f} despues={after:.3f} delta={delta:.3f}")
if abs(delta) < 0.05:
    raise SystemExit("[FAIL] El robot no se movio de forma medible en /odom.")
print("[PASS] Movimiento visible verificado por /odom.")
PY
