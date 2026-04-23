#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="$repo_root/.venv/bin/python"

if [[ ! -x "$python_bin" ]]; then
  echo "Falta .venv/bin/python. Ejecuta ./scripts/bootstrap_go2_camera_host.sh" >&2
  exit 1
fi

# shellcheck disable=SC1091
source "$repo_root/scripts/source_unitree_go2_env.sh"

if ! "$python_bin" -c "import unitree_sdk2py, cyclonedds, cv2, numpy, rclpy" >/dev/null 2>&1; then
  echo "Falta la pila Python de camara Go2 en el host. Ejecuta ./scripts/bootstrap_go2_camera_host.sh" >&2
  exit 1
fi

exec "$python_bin" "$repo_root/tools/go2_front_camera_bridge.py" "$@"
