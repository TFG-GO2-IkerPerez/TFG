#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="$repo_root/.venv/bin/python"
compose_file="$repo_root/compose/compose.yaml"
down_stack_script="$repo_root/scripts/down_tfg_stack.sh"
scenario_script="$repo_root/scripts/run_mock_scenarios.sh"

export PYTHONPATH="$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/mocks/mock_hw:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/apps/voice_gateway"
export PYTHONDONTWRITEBYTECODE=1
export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_TRANSCRIBER="${VOICE_GATEWAY_TRANSCRIBER:-mock}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="${VOICE_GATEWAY_USE_ROS_ORCHESTRATOR:-1}"

mapfile -t files_to_compile < <(find "$repo_root/ros2_ws/src" "$repo_root/tests" "$repo_root/scripts" "$repo_root/tools" -type f -name "*.py")

wait_ros_mock_workspace_ready() {
  local deadline=$((SECONDS + 180))
  while (( SECONDS < deadline )); do
    if docker compose -f "$compose_file" exec -T ros-mock-stack bash -lc "test -f /opt/tfg_ws/install/setup.bash" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done

  echo "ros-mock-stack no termino de preparar /opt/tfg_ws/install/setup.bash dentro del tiempo esperado." >&2
  return 1
}

cleanup() {
  bash "$down_stack_script" >/dev/null 2>&1 || true
  bash "$repo_root/scripts/clean_repo.sh"
}
trap cleanup EXIT

bash "$down_stack_script" >/dev/null 2>&1 || true

if [[ -x "$python_bin" ]] && "$python_bin" -c "import pytest" >/dev/null 2>&1; then
  "$python_bin" -m pytest
  "$python_bin" -m py_compile "${files_to_compile[@]}"
else
  python3 -m pytest
  python3 -m py_compile "${files_to_compile[@]}"
fi

docker compose -f "$compose_file" --profile dev --profile voice --profile sim config --quiet
docker compose -f "$compose_file" --profile hw config --quiet
bash "$repo_root/scripts/build_docker_stack.sh"
docker compose -f "$compose_file" --profile sim up -d ros-mock-stack
wait_ros_mock_workspace_ready
docker compose -f "$compose_file" --profile sim up -d voice-gateway-mock
sleep 8
bash "$repo_root/scripts/smoke_gateway.sh"
bash "$scenario_script"
