#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose_file="$repo_root/compose/compose.yaml"

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "El perfil hw-release solo esta soportado oficialmente en Ubuntu 22.04 nativo con Docker Engine." >&2
  exit 1
fi

namespace="${TFG_GHCR_NAMESPACE:-ghcr.io/tfg-go2-ikerperez}"
tag="${1:-${TFG_RELEASE_TAG:-stable}}"
export TFG_RELEASE_IMAGE="${TFG_RELEASE_IMAGE:-${namespace}/robot-release:${tag}}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="${VOICE_GATEWAY_USE_ROS_ORCHESTRATOR:-1}"

bash "$repo_root/scripts/pull_ghcr_images.sh" "$tag"
docker compose -f "$compose_file" --profile hw-release up -d ros-hw-release voice-gateway-hw-release
docker compose -f "$compose_file" ps

echo "Stack hardware desde GHCR levantado en Docker host-network."
echo "Imagen: ${TFG_RELEASE_IMAGE}"
echo "Gateway: http://127.0.0.1:8000"
echo "Parar: ./scripts/down_tfg_stack.sh"
