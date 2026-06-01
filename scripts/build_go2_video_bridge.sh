#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
workspace_root="$repo_root/ros2_ws"

if [[ ! -d "$workspace_root/src/go2_video_bridge" && ! -d "$workspace_root/src/bridges/go2_video_bridge" ]]; then
  echo "No existe el paquete go2_video_bridge en $workspace_root/src." >&2
  exit 1
fi

# shellcheck disable=SC1091
export TFG_SOURCE_WORKSPACE_OVERLAY=0
source "$repo_root/scripts/source_unitree_go2_env.sh"
unset TFG_SOURCE_WORKSPACE_OVERLAY

cd "$workspace_root"
colcon build --packages-select go2_video_bridge --symlink-install

echo "[PASS] go2_video_bridge compilado."
echo "Setup: $workspace_root/install/setup.bash"
