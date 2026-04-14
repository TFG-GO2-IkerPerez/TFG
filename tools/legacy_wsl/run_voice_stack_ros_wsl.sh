#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
wsl_root="${HOME}/TFG"
log_dir="${wsl_root}/logs"
runtime_dir="${wsl_root}/runtime"
mkdir -p "$log_dir" "$runtime_dir"

export ROS_AUTOMATIC_DISCOVERY_RANGE="${ROS_AUTOMATIC_DISCOVERY_RANGE:-LOCALHOST}"
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_fastrtps_cpp}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR=1

AMENT_TRACE_SETUP_FILES="${AMENT_TRACE_SETUP_FILES:-}"
set +u
source /opt/ros/jazzy/setup.bash
source "$repo_root/tfg_ws/install/setup.bash"
set -u

orchestrator_log="${log_dir}/voice_orchestrator.log"
gateway_log="${log_dir}/voice_gateway_https.log"
orchestrator_pid_file="${runtime_dir}/voice_orchestrator.pid"

ros2 run task_manager voice_orchestrator >"$orchestrator_log" 2>&1 &
orchestrator_pid=$!
printf '%s\n' "$orchestrator_pid" >"$orchestrator_pid_file"

cleanup() {
  if kill -0 "${orchestrator_pid:-0}" >/dev/null 2>&1; then
    kill "$orchestrator_pid" >/dev/null 2>&1 || true
    wait "$orchestrator_pid" 2>/dev/null || true
  fi
  rm -f "$orchestrator_pid_file"
}
trap cleanup EXIT

for _ in $(seq 1 20); do
  if ros2 service list | grep -q '^/hri/submit_high_level_command$'; then
    break
  fi
  sleep 1
done

echo "Orquestador ROS listo. Logs: $orchestrator_log"
echo "Lanzando gateway HTTPS con ROS. Logs: $gateway_log"

bash "$repo_root/scripts/run_https_gateway_wsl.sh" 2>&1 | tee "$gateway_log"
