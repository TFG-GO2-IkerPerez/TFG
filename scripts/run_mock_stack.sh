#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose_file="$repo_root/compose/compose.yaml"

export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_TRANSCRIBER="${VOICE_GATEWAY_TRANSCRIBER:-mock}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="${VOICE_GATEWAY_USE_ROS_ORCHESTRATOR:-1}"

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

wait_ros_mock_service_ready() {
  local service_name="${1:-/hri/submit_high_level_command}"
  local deadline=$((SECONDS + 180))
  while (( SECONDS < deadline )); do
    if docker compose -f "$compose_file" exec -T ros-mock-stack bash -lc "source /opt/ros/humble/setup.bash && if [ -f /opt/tfg_ws/install/setup.bash ]; then source /opt/tfg_ws/install/setup.bash; fi && ros2 service list | grep -Fx '$service_name'" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done

  echo "ros-mock-stack no expuso el servicio $service_name dentro del tiempo esperado." >&2
  return 1
}

bash "$repo_root/scripts/down_tfg_stack.sh" >/dev/null 2>&1 || true
bash "$repo_root/scripts/build_docker_stack.sh"
docker compose -f "$compose_file" --profile sim up -d ros-mock-stack
wait_ros_mock_workspace_ready
wait_ros_mock_service_ready "/hri/submit_high_level_command"
docker compose -f "$compose_file" --profile sim up -d voice-gateway-mock
docker compose -f "$compose_file" ps

echo "Stack mock levantado en Docker."
echo "Gateway: http://127.0.0.1:8000"
echo "Escenarios: bash ./scripts/run_mock_scenarios.sh"
echo "Parar: ./scripts/down_tfg_stack.sh"
