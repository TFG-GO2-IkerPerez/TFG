#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose_file="$repo_root/compose/compose.yaml"
namespace="${TFG_GHCR_NAMESPACE:-ghcr.io/tfg-go2-ikerperez}"
tag="${1:-${TFG_RELEASE_TAG:-stable}}"
package_suffix="-internal"

if [[ "${tag}" == "stable" || "${tag}" =~ ^v ]]; then
  package_suffix=""
fi

export TFG_RELEASE_IMAGE="${TFG_RELEASE_IMAGE:-${namespace}/robot-release${package_suffix}:${tag}}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="${VOICE_GATEWAY_USE_ROS_ORCHESTRATOR:-0}"

"$repo_root/scripts/pull_ghcr_images.sh" "$tag"

cleanup() {
  "$repo_root/scripts/down_tfg_stack.sh" >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker compose -f "$compose_file" --profile release up -d voice-gateway-release
"$repo_root/scripts/smoke_gateway.sh"
docker compose -f "$compose_file" ps

echo "GHCR release image validated successfully: ${TFG_RELEASE_IMAGE}"
