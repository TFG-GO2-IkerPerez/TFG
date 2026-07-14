#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tmp_dir="$(mktemp -d -t tfg-go2-command-bridge.XXXXXX)"
log_file="$tmp_dir/bridge.log"
pid_file="$tmp_dir/bridge.pid"
bridge_pid=""

cleanup() {
  if [[ -n "$bridge_pid" ]] && kill -0 "$bridge_pid" 2>/dev/null; then
    kill -INT "$bridge_pid" 2>/dev/null || true
    wait "$bridge_pid" 2>/dev/null || true
  fi
  rm -rf "$tmp_dir"
}
trap cleanup EXIT INT TERM

export ROS_LOCALHOST_ONLY=1
export TFG_GO2_BRIDGE_BACKEND=dry_run
export TFG_GO2_BRIDGE_ARMED=0

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

TFG_GO2_BRIDGE_PID_FILE="$pid_file" \
  "$repo_root/scripts/run_go2_command_bridge.sh" --dry-run >"$log_file" 2>&1 &
bridge_pid=$!

"$repo_root/.venv/bin/python" - <<'PY'
from __future__ import annotations

import json
import time
from datetime import datetime, timezone

import rclpy
from rclpy.node import Node
from std_msgs.msg import String

move_payload = {
    "schema": "tfg.go2.real_command.v1",
    "topic": "/tfg/go2/high_level_command",
    "category": "locomotion",
    "vendor_routing": {
        "api_name": "Move",
        "api_id": 1008,
        "is_stop": False,
        "capped_velocity": {"vx": 0.05, "vy": 0.0, "vyaw": 0.0},
    },
    "parameters": {
        "dx_m": 0.05,
        "dy_m": 0.0,
        "dyaw_rad": 0.0,
        "bounded": True,
        "stop_after": True,
    },
}
stop_payload = {
    "schema": "tfg.go2.real_command.v1",
    "timestamp": datetime.now(timezone.utc).isoformat(),
    "command_id": "smoke-stop-command",
    "mode": "hardware",
    "category": "safety",
    "action": "stop",
    "target": "system",
    "parameters": {"zero_motion": True, "clear_queue": True},
    "transport": "ros2_topic",
    "topic": "/tfg/go2/high_level_command",
    "msg_type": "std_msgs/msg/String",
    "armed_flags": {
        "motion": False,
        "navigation": False,
        "arm": False,
        "full": False,
    },
    "vendor_routing": {
        "command_set": "go2_sport_mode_2026_06",
        "api_name": "StopMove",
        "api_id": 1003,
        "verify_on_robot": True,
        "profile": "safe_lab",
        "is_stop": True,
        "requires_confirmation": False,
        "physical_send": True,
        "deduplicated": False,
        "rationale": "Parada enrutada a StopMove (nunca Move(0,0,0)).",
    },
}

rclpy.init()
node = Node("go2_command_bridge_smoke")
events: list[dict[str, object]] = []
node.create_subscription(
    String,
    "/tfg/go2/command_bridge/status",
    lambda message: events.append(json.loads(message.data)),
    20,
)
publisher = node.create_publisher(String, "/tfg/go2/high_level_command", 20)

deadline = time.monotonic() + 8.0
while publisher.get_subscription_count() < 1 and time.monotonic() < deadline:
    rclpy.spin_once(node, timeout_sec=0.1)
if publisher.get_subscription_count() != 1:
    raise SystemExit("[FAIL] El bridge dry-run no aparece en el grafo ROS2 local.")

publisher.publish(String(data=json.dumps(move_payload, sort_keys=True)))
deadline = time.monotonic() + 5.0
while time.monotonic() < deadline:
    rclpy.spin_once(node, timeout_sec=0.1)
    if any(event.get("state") == "completed" for event in events):
        break

states = [str(event.get("state")) for event in events]
if "queued" not in states or "completed" not in states:
    raise SystemExit(f"[FAIL] Ciclo dry-run incompleto: {states}")

publisher.publish(String(data=json.dumps(stop_payload, sort_keys=True)))
deadline = time.monotonic() + 5.0
while time.monotonic() < deadline:
    rclpy.spin_once(node, timeout_sec=0.1)
    if any(
        event.get("command_id") == stop_payload["command_id"]
        and event.get("state") == "priority_stop_dispatched"
        for event in events
    ):
        break
stop_states = [
    str(event.get("state"))
    for event in events
    if event.get("command_id") == stop_payload["command_id"]
]
if "queued" not in stop_states or "priority_stop_dispatched" not in stop_states:
    raise SystemExit(f"[FAIL] StopMove dry-run incompleto: {stop_states}")

node.destroy_node()
rclpy.shutdown()
print(
    "[PASS] Go2 command bridge dry-run: "
    f"Move={' -> '.join(states)}; StopMove={' -> '.join(stop_states)}"
)
PY

if ! kill -0 "$bridge_pid" 2>/dev/null; then
  cat "$log_file" >&2
  printf '[FAIL] El bridge termino antes de completar el smoke.\n' >&2
  exit 1
fi

if [[ ! -s "$pid_file" ]]; then
  cat "$log_file" >&2
  printf '[FAIL] El launcher no publico el PID gestionado del bridge.\n' >&2
  exit 1
fi
managed_pid="$(<"$pid_file")"
if [[ ! "$managed_pid" =~ ^[1-9][0-9]*$ ]] || ! kill -0 "$managed_pid" 2>/dev/null; then
  cat "$log_file" >&2
  printf '[FAIL] PID gestionado invalido o inactivo: %s\n' "$managed_pid" >&2
  exit 1
fi

kill -TERM "$managed_pid"
set +e
wait "$bridge_pid"
bridge_rc=$?
set -e
bridge_pid=""
if [[ "$bridge_rc" -ne 0 ]]; then
  cat "$log_file" >&2
  printf '[FAIL] El bridge no cerro limpiamente con SIGTERM (exit=%s).\n' "$bridge_rc" >&2
  exit 1
fi
if [[ -e "$pid_file" ]]; then
  printf '[FAIL] El PID file gestionado no se retiro tras cerrar el bridge.\n' >&2
  exit 1
fi

printf '[PASS] Bridge Go2 validado sin SDK2, red de robot ni actuacion.\n'
