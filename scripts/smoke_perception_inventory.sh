#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

export TFG_REPO_ROOT="$repo_root"
export PYTHONPATH="$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/bridges/perception_bridge:${PYTHONPATH:-}"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

"$python_bin" -m pytest -q tests/test_perception_inventory_gateway_contract.py

echo "[PASS] perception inventory spatial contract validated"
