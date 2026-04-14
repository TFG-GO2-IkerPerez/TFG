#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="$repo_root/.venv/bin/python"
compose_file="$repo_root/compose/compose.yaml"
down_stack_script="$repo_root/scripts/down_tfg_stack.sh"

export PYTHONPATH="$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/mocks/mock_hw:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/apps/voice_gateway"
export PYTHONDONTWRITEBYTECODE=1
export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_TRANSCRIBER="${VOICE_GATEWAY_TRANSCRIBER:-mock}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="${VOICE_GATEWAY_USE_ROS_ORCHESTRATOR:-1}"

mapfile -t files_to_compile < <(find "$repo_root/ros2_ws/src" "$repo_root/tests" "$repo_root/scripts" "$repo_root/tools" -type f -name "*.py")

cleanup() {
  "$down_stack_script" >/dev/null 2>&1 || true
  "$repo_root/scripts/clean_repo.sh"
}
trap cleanup EXIT

if [[ -x "$python_bin" ]] && "$python_bin" -c "import pytest" >/dev/null 2>&1; then
  "$python_bin" -m pytest
  "$python_bin" -m py_compile "${files_to_compile[@]}"
else
  python3 -m pytest
  python3 -m py_compile "${files_to_compile[@]}"
fi

docker compose -f "$compose_file" --profile dev --profile voice --profile sim config --quiet
docker compose -f "$compose_file" --profile hw config --quiet
"$repo_root/scripts/build_docker_stack.sh"
docker compose -f "$compose_file" --profile sim up -d ros-mock-stack voice-gateway-mock
sleep 8
"$repo_root/scripts/smoke_gateway.sh"
