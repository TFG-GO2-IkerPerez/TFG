#!/usr/bin/env bash
# Auditor offline del inventario de percepcion sim-to-real.
# Valida el contrato tfg.perception.inventory.v1, las affordances por clase y la
# puerta scan-first sin arrancar ROS/Gazebo/YOLO.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
bridge_src="$repo_root/ros2_ws/src/bridges/perception_bridge"
gateway_src="$repo_root/ros2_ws/src/apps/voice_gateway"
mock_src="$repo_root/ros2_ws/src/mocks/mock_hw"
tools_src="$repo_root/tools"

export PYTHONPATH="$bridge_src:$gateway_src:$mock_src:$tools_src${PYTHONPATH:+:$PYTHONPATH}"
python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi
exec "$python_bin" "$repo_root/tools/audit_perception_inventory_contract.py" "$@"
