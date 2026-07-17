#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose_file="$repo_root/compose/compose.yaml"

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "El perfil hw solo esta soportado oficialmente en Ubuntu 22.04 nativo con Docker Engine." >&2
  exit 1
fi

export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="${VOICE_GATEWAY_USE_ROS_ORCHESTRATOR:-1}"
# The hw entrypoint is read-only by contract; do not inherit simulation or D1
# activation flags from a developer shell.
export TFG_TARGET_MODE="HARDWARE_SAFE_LAB"
export VOICE_GATEWAY_SIMULATION_AUTO_EXECUTE_DIALOGUE="0"
export TFG_D1_HARDWARE_ARM_CAPABILITY_ENABLE="0"

bash "$repo_root/scripts/build_docker_stack.sh"
docker compose -f "$compose_file" --profile hw up -d ros-hw-stack voice-gateway-hw
docker compose -f "$compose_file" ps

echo "Stack hardware levantado en Docker host-network."
echo "Gateway: http://127.0.0.1:8000"
echo "Parar: docker compose -f compose/compose.yaml down"
