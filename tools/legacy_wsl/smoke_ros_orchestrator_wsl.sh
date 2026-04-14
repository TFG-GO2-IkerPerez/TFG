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

ros2 run task_manager voice_orchestrator >/tmp/voice_orchestrator.log 2>&1 &
orchestrator_pid=$!

cleanup() {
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

ros2 service list | grep '^/hri/submit_high_level_command$'
ros2 service call \
  /hri/submit_high_level_command \
  go2_d1_interfaces/srv/SubmitHighLevelCommand \
  "{text: 'robot, avanza medio metro', source: 'smoke_ros', auto_confirm: false}"
