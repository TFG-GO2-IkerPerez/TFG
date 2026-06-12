#!/usr/bin/env bash
# Lanza Foxglove Bridge para visualizar el grafo ROS del TFG desde
# Foxglove Studio (app o https://app.foxglove.dev) via ws://<host>:8765.
# Complementa a RViz para evidencias y depuracion web; no lo sustituye.
#
# Uso: ./scripts/run_foxglove_bridge.sh [puerto]
set -euo pipefail

port="${1:-8765}"
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

if ! ros2 pkg prefix foxglove_bridge >/dev/null 2>&1; then
  echo "[FAIL] foxglove_bridge no instalado. Ejecuta scripts/bootstrap_observability_tools.sh" >&2
  exit 1
fi

echo "[TFG] Foxglove Bridge en ws://0.0.0.0:${port} (ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-42})"
exec ros2 launch foxglove_bridge foxglove_bridge_launch.xml port:="$port"
