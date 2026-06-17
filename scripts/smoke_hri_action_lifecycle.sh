#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
port="${VOICE_GATEWAY_PORT:-8000}"
if (($# > 0)); then
  command_text="$*"
else
  command_text="robot, ve a la estacion de carga"
fi
# Dense semantic maps can legitimately trigger Nav2 recovery behaviors before
# completion. Keep this timeout above the observed worst-case recovery path.
timeout_seconds="${TFG_HRI_LIFECYCLE_TIMEOUT_S:-180}"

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
echo "[TFG] Timeout lifecycle: ${timeout_seconds}s"

curl -fsS "http://127.0.0.1:${port}/api/health" >/dev/null

if ! timeout --kill-after=1s 12 ros2 topic echo --once /tfg/hri/action_state >/dev/null 2>&1; then
  echo "[FAIL] /tfg/hri/action_state no publica estado inicial." >&2
  exit 1
fi
echo "[PASS] Topico /tfg/hri/action_state vivo"

baseline_event_id="$(
  VOICE_GATEWAY_PORT="$port" python3 - <<'PY'
import json
import os
import urllib.request

base = f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}"
with urllib.request.urlopen(base + "/api/runtime/events-snapshot", timeout=5) as response:
    payload = json.loads(response.read().decode())
events = payload.get("events") or []
last_id = 0
for event in events:
    try:
        last_id = max(last_id, int(event.get("id", 0)))
    except Exception:
        pass
print(last_id)
PY
)"
echo "[TFG] Baseline runtime event id: ${baseline_event_id}"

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

VOICE_GATEWAY_PORT="$port" TIMEOUT_SECONDS="$timeout_seconds" BASELINE_EVENT_ID="$baseline_event_id" python3 - <<'PY'
import json
import os
import time
import urllib.request

base = f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}"
deadline = time.monotonic() + float(os.environ["TIMEOUT_SECONDS"])
baseline_event_id = int(os.environ.get("BASELINE_EVENT_ID") or "0")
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
    time.sleep(0.15)
else:
    raise SystemExit(f"[FAIL] Timeout esperando fase terminal. Vistas={seen} ultimo={last_state}")

with urllib.request.urlopen(
    base + f"/api/runtime/events-snapshot?last_id={baseline_event_id}", timeout=5
) as response:
    event_payload = json.loads(response.read().decode())
event_phases: list[str] = []
action_id = last_state.get("action_id")
for event in event_payload.get("events", []):
    state = event.get("state", {})
    if not isinstance(state, dict):
        continue
    if action_id and state.get("action_id") not in {action_id, "none"}:
        continue
    phase = str(state.get("phase", ""))
    if phase:
        event_phases.append(phase)

combined = []
source_phases = event_phases if event_phases else seen
for phase in source_phases:
    if not combined or combined[-1] != phase:
        combined.append(phase)
if seen and seen[-1] not in combined:
    combined.append(seen[-1])

if "dispatching" not in combined and "navigating" not in combined and "dwell" not in combined:
    raise SystemExit(
        f"[FAIL] No se vio dispatching/navigating/dwell. "
        f"Snapshots={seen} eventos={event_phases} ultimo={last_state}"
    )
if last_state.get("phase") != "completed":
    raise SystemExit(f"[FAIL] La accion no completo limpia: {last_state}")
if last_state.get("can_accept_normal_command") is not True:
    raise SystemExit(f"[FAIL] El gateway no libero nuevas ordenes: {last_state}")
if not last_state.get("suggested_next_actions"):
    raise SystemExit(f"[FAIL] No hay suggested_next_actions: {last_state}")
print("[PASS] Lifecycle HRI completo: " + " -> ".join(combined))
PY
