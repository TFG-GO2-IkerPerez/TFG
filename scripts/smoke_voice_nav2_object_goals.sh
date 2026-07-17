#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd -- "$script_dir/.." && pwd)"
port="${VOICE_GATEWAY_PORT:-8000}"
timeout_seconds="${TFG_OBJECT_GOAL_TIMEOUT_S:-180}"
retreat_between_goals="${TFG_OBJECT_GOAL_RETREAT:-1}"

echo "[TFG] Smoke objetivos interactuables -> Nav2"
echo "[TFG] Gateway: http://127.0.0.1:${port}"
echo "[TFG] Timeout por objeto: ${timeout_seconds}s"
echo "[TFG] Repliegue entre objetos: ${retreat_between_goals}"

curl -fsS "http://127.0.0.1:${port}/api/health" >/dev/null

runtime_env="$repo_root/var/voice_nav2_demo/latest/runtime.env"
if [[ -f "$runtime_env" ]]; then
  # The launcher owns the isolated DDS profile. Reuse that exact transport so
  # this smoke also works when invoked from an ordinary domain-0 terminal.
  # shellcheck disable=SC1090
  source "$runtime_env"
  export ROS_DOMAIN_ID="$TFG_SIM_ROS_DOMAIN_ID"
  export ROS_LOCALHOST_ONLY="$TFG_SIM_ROS_LOCALHOST_ONLY"
  if [[ -n "${TFG_SIM_CYCLONEDDS_URI:-}" ]]; then
    export CYCLONEDDS_URI="$TFG_SIM_CYCLONEDDS_URI"
  else
    unset CYCLONEDDS_URI
  fi
fi

publish_object_inventory_fixture() {
  # Exercise the same inventory boundary used by real perception. Static parser
  # coordinates are selectors only and must never authorize object motion.
  TFG_REPO_ROOT="$repo_root" VOICE_GATEWAY_PORT="$port" python3 - <<'PY'
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

root = Path(os.environ["TFG_REPO_ROOT"])
sys.path.insert(0, str(root / "ros2_ws/src/mocks/mock_hw"))
sys.path.insert(0, str(root / "ros2_ws/src/core/intent_parser"))

from mock_hw.environment_discovery import discovery_inventory_for_scenario

payload = discovery_inventory_for_scenario(
    "lab_semantic",
    max_range_m=10.0,
    updated_at=datetime.now(timezone.utc).isoformat(),
)
message = f"data: {json.dumps(json.dumps(payload, ensure_ascii=False))}"
publish = subprocess.run(
    [
        "ros2",
        "topic",
        "pub",
        "--rate",
        "2",
        "--times",
        "8",
        "--wait-matching-subscriptions",
        "1",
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
    timeout=30,
)
if publish.returncode != 0:
    raise SystemExit(
        "[FAIL] No se pudo publicar el inventario semantico: "
        f"{publish.stderr.strip() or publish.stdout.strip()}"
    )

expected = {"bottle_green", "ball_orange", "box_blue", "button_red"}
endpoint = (
    f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}"
    "/api/perception/inventory"
)
deadline = time.monotonic() + 12.0
while time.monotonic() < deadline:
    try:
        with urllib.request.urlopen(endpoint, timeout=2) as response:
            body = json.loads(response.read().decode())
        detections = (body.get("inventory") or {}).get("detections") or []
        ready = {
            str(item.get("object_id"))
            for item in detections
            if isinstance(item, dict)
            and item.get("motion_target_ready") is True
            and item.get("validated") is True
            and str(item.get("color") or "") not in {"", "unknown"}
        }
        if expected <= ready:
            print("[PASS] Inventario semantico localizado preparado para Nav2.")
            break
    except (OSError, ValueError, urllib.error.URLError):
        pass
    time.sleep(1)
else:
    raise SystemExit(
        "[FAIL] El gateway no recibio los cuatro objetivos semanticos validados."
    )
PY
}

publish_object_inventory_fixture

VOICE_GATEWAY_PORT="$port" TIMEOUT_SECONDS="$timeout_seconds" RETREAT_BETWEEN_GOALS="$retreat_between_goals" python3 - <<'PY'
import json
import os
import time
import urllib.request

base = f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}"
timeout_seconds = float(os.environ["TIMEOUT_SECONDS"])
retreat_between_goals = os.environ.get("RETREAT_BETWEEN_GOALS", "1") not in {
    "0",
    "false",
    "False",
}
terminal = {"completed", "failed", "blocked", "canceled", "emergency_stopped"}
commands = [
    "robot, ve a la botella verde",
    "robot, acercate a la pelota naranja",
    "robot, inspecciona la caja azul",
    "robot, acercate al boton rojo",
]


def request_json(path: str, payload: dict[str, object] | None = None) -> dict[str, object]:
    if payload is None:
        with urllib.request.urlopen(base + path, timeout=5) as response:
            return json.loads(response.read().decode())
    request = urllib.request.Request(
        base + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode())


def action_state() -> dict[str, object]:
    return dict(request_json("/api/runtime/action-state").get("state") or {})


def execute_and_wait(text: str, *, source: str) -> dict[str, object]:
    before = action_state()
    previous_action_id = str(before.get("action_id") or "")
    payload = {
        "text": text,
        "auto_confirm": True,
        "allow_preempt": True,
        "source": source,
    }
    response = request_json("/api/text-command", payload)
    command = dict(response.get("command") or {})
    outcome = dict(response.get("outcome") or {})
    print(
        "[TFG] comando="
        f"{text!r} action={command.get('action')} params={command.get('parameters')}",
        flush=True,
    )
    if not outcome.get("executed"):
        raise SystemExit(f"[FAIL] Gateway no ejecuto la orden: {response}")

    deadline = time.monotonic() + timeout_seconds
    last_phase = ""
    final: dict[str, object] | None = None
    while time.monotonic() < deadline:
        state = action_state()
        action_id = str(state.get("action_id") or "")
        phase = str(state.get("phase") or "idle")
        if action_id == previous_action_id:
            time.sleep(0.2)
            continue
        if phase != last_phase:
            print(
                "[TFG] "
                f"action_id={action_id} "
                f"phase={phase} action={state.get('action')} "
                f"goal={state.get('goal_label')} msg={state.get('message')}",
                flush=True,
            )
            last_phase = phase
        if phase in terminal:
            final = state
            break
        time.sleep(1.0)
    if final is None:
        raise SystemExit(f"[FAIL] Timeout esperando objetivo: {text}")
    if final.get("phase") != "completed":
        raise SystemExit(f"[FAIL] Objetivo no completo: {text} -> {final}")
    return final


for index, text in enumerate(commands):
    execute_and_wait(text, source="smoke_voice_nav2_object_goals")
    if retreat_between_goals and index < len(commands) - 1:
        execute_and_wait(
            "robot, vuelve a casa",
            source="smoke_voice_nav2_object_goals_retreat",
        )

print("[PASS] Todos los objetos interactuables completaron con Nav2.", flush=True)
PY
