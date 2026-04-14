#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
workspace_root="$repo_root/tfg_ws"

export ROS_AUTOMATIC_DISCOVERY_RANGE="${ROS_AUTOMATIC_DISCOVERY_RANGE:-LOCALHOST}"
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_fastrtps_cpp}"

AMENT_TRACE_SETUP_FILES="${AMENT_TRACE_SETUP_FILES:-}"
set +u
source /opt/ros/jazzy/setup.bash
cd "$workspace_root"
source install/setup.bash
set -u

ros2 run task_manager voice_orchestrator >/tmp/voice_orchestrator_http.log 2>&1 &
orchestrator_pid=$!

cleanup() {
  kill "${api_pid:-}" 2>/dev/null || true
  wait "${api_pid:-0}" 2>/dev/null || true
  kill "$orchestrator_pid" 2>/dev/null || true
  wait "$orchestrator_pid" 2>/dev/null || true
}
trap cleanup EXIT

for _ in $(seq 1 20); do
  if ros2 service list | grep -q '^/hri/submit_high_level_command$'; then
    break
  fi
  sleep 1
done

cd "$repo_root"
export PYTHONPATH="$repo_root/tfg_ws/src/intent_parser:$repo_root/tfg_ws/src/safety_supervisor:$repo_root/tfg_ws/src/mock_hw:$repo_root/tfg_ws/src/task_manager:$repo_root/tfg_ws/src/voice_gateway${PYTHONPATH:+:$PYTHONPATH}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR=1
"$repo_root/.venv/bin/python" -m uvicorn voice_gateway.app:app --host 127.0.0.1 --port 8020 >/tmp/voice_gateway_ros.log 2>&1 &
api_pid=$!

for _ in $(seq 1 20); do
  if curl -fsS http://127.0.0.1:8020/api/health >/tmp/voice_gateway_ros_health.json 2>/dev/null; then
    break
  fi
  sleep 1
done

curl -fsS http://127.0.0.1:8020/api/health
echo
curl -fsS \
  -X POST http://127.0.0.1:8020/api/text-command \
  -H "Content-Type: application/json" \
  -d '{"text":"abre pinza","auto_confirm":false,"source":"http_ros"}'
echo
