#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose_file="$repo_root/compose/compose.yaml"
namespace="${TFG_GHCR_NAMESPACE:-ghcr.io/tfg-go2-ikerperez}"
tag="${1:-${TFG_RELEASE_TAG:-stable}}"
package_suffix="-internal"
scenario_script="$repo_root/scripts/run_mock_scenarios.sh"

if [[ "${tag}" == "stable" || "${tag}" =~ ^v ]]; then
  package_suffix=""
fi

export TFG_RELEASE_IMAGE="${TFG_RELEASE_IMAGE:-${namespace}/robot-release${package_suffix}:${tag}}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="${VOICE_GATEWAY_USE_ROS_ORCHESTRATOR:-0}"

assert_gateway_port_free() {
  python3 - <<'PY'
import socket
import sys
import time

last_error = None
for _ in range(10):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 8000))
        sock.close()
        sys.exit(0)
    except OSError as exc:
        last_error = exc
        time.sleep(1)
    finally:
        sock.close()

raise SystemExit(f"El puerto 8000 sigue ocupado despues del teardown del stack TFG: {last_error}")
PY
}

cleanup() {
  "$repo_root/scripts/down_tfg_stack.sh" >/dev/null 2>&1 || true
}
trap cleanup EXIT

"$repo_root/scripts/down_tfg_stack.sh" >/dev/null 2>&1 || true
assert_gateway_port_free
"$repo_root/scripts/pull_ghcr_images.sh" "$tag"

docker compose -f "$compose_file" --profile release up -d voice-gateway-release
"$repo_root/scripts/smoke_gateway.sh"
"$scenario_script"
docker compose -f "$compose_file" ps

echo "GHCR release image validated successfully: ${TFG_RELEASE_IMAGE}"
