#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
port="${VOICE_GATEWAY_PORT:-8000}"
if (($# > 0)); then
  command_text="$*"
else
  command_text="robot, ve a la estacion de carga"
fi
timeout_seconds="${TFG_HRI_LIFECYCLE_TIMEOUT_S:-75}"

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

echo "[TFG] Smoke lifecycle HRI action_state"
echo "[TFG] Gateway: http://127.0.0.1:${port}"
echo "[TFG] Comando: ${command_text}"
echo "[TFG] ROS_DOMAIN_ID=${ROS_DOMAIN_ID}"

curl -fsS "http://127.0.0.1:${port}/api/health" >/dev/null

if ! timeout --kill-after=1s 12 ros2 topic echo --once /tfg/hri/action_state >/dev/null 2>&1; then
  echo "[FAIL] /tfg/hri/action_state no publica estado inicial." >&2
  exit 1
fi
echo "[PASS] Topico /tfg/hri/action_state vivo"

COMMAND_TEXT="$command_text" VOICE_GATEWAY_PORT="$port" python3 - <<'PY'
import json
import os
import urllib.request

request = urllib.request.Request(
    f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}/api/text-command",
    data=json.dumps(
        {
            "text": os.environ["COMMAND_TEXT"],
            "auto_confirm": True,
            "source": "smoke_hri_action_lifecycle",
        }
    ).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(request, timeout=30) as response:
    body = json.loads(response.read().decode())
print(json.dumps(body, ensure_ascii=False, sort_keys=True))
if not body.get("outcome", {}).get("executed"):
    raise SystemExit(f"[FAIL] Gateway no ejecuto la orden: {body}")
PY

VOICE_GATEWAY_PORT="$port" TIMEOUT_SECONDS="$timeout_seconds" python3 - <<'PY'
import json
import os
import time
import urllib.request

base = f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}"
deadline = time.monotonic() + float(os.environ["TIMEOUT_SECONDS"])
seen: list[str] = []
last_state: dict[str, object] = {}
terminal = {"completed", "failed", "blocked", "canceled", "emergency_stopped"}

while time.monotonic() < deadline:
    with urllib.request.urlopen(base + "/api/runtime/action-state", timeout=5) as response:
        payload = json.loads(response.read().decode())
    state = payload.get("state", {})
    phase = str(state.get("phase", "idle"))
    if not seen or seen[-1] != phase:
        print(f"[TFG] phase={phase} action={state.get('action')} msg={state.get('message')}")
        seen.append(phase)
    last_state = state
    if phase in terminal and phase != "idle":
        break
    time.sleep(0.5)
else:
    raise SystemExit(f"[FAIL] Timeout esperando fase terminal. Vistas={seen} ultimo={last_state}")

if "dispatching" not in seen and "navigating" not in seen:
    raise SystemExit(f"[FAIL] No se vio dispatching/navigating. Vistas={seen} ultimo={last_state}")
if last_state.get("phase") != "completed":
    raise SystemExit(f"[FAIL] La accion no completo limpia: {last_state}")
if last_state.get("can_accept_normal_command") is not True:
    raise SystemExit(f"[FAIL] El gateway no libero nuevas ordenes: {last_state}")
if not last_state.get("suggested_next_actions"):
    raise SystemExit(f"[FAIL] No hay suggested_next_actions: {last_state}")
print("[PASS] Lifecycle HRI completo: " + " -> ".join(seen))
PY
