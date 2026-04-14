#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose_file="$repo_root/compose/compose.yaml"

export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_TRANSCRIBER="${VOICE_GATEWAY_TRANSCRIBER:-mock}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="${VOICE_GATEWAY_USE_ROS_ORCHESTRATOR:-1}"

"$repo_root/scripts/build_docker_stack.sh"
docker compose -f "$compose_file" --profile sim up -d ros-mock-stack voice-gateway-mock
docker compose -f "$compose_file" ps

echo "Stack mock levantado en Docker."
echo "Gateway: http://127.0.0.1:8000"
echo "Parar: docker compose -f compose/compose.yaml down"
