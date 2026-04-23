#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ros_topic="${TFG_GO2_FRONT_CAMERA_TOPIC:-/go2/front_camera/image_raw}"
rviz_template="$repo_root/config/rviz/go2_front_camera.rviz"
bridge_log_dir="$repo_root/var/go2_camera"
bridge_args=()

# shellcheck disable=SC1091
source "$repo_root/scripts/source_unitree_go2_env.sh"

usage() {
  cat <<EOF
Uso:
  ./scripts/go2_front_camera_rviz.sh [opciones del bridge]

Ejemplos:
  ./scripts/go2_front_camera_rviz.sh --interface enp2s0
  ./scripts/go2_front_camera_rviz.sh --interface enp2s0 --mode dds
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ros-topic)
      [[ $# -ge 2 ]] || { echo "Falta valor para --ros-topic" >&2; exit 1; }
      ros_topic="$2"
      bridge_args+=("$1" "$2")
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      bridge_args+=("$1")
      shift
      ;;
  esac
done

if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  echo "[SKIP] No hay DISPLAY/WAYLAND_DISPLAY. Abre este script desde el escritorio Ubuntu local." >&2
  exit 2
fi

if [[ ! -f "$rviz_template" ]]; then
  echo "No existe la configuracion RViz: $rviz_template" >&2
  exit 1
fi

mkdir -p "$bridge_log_dir"
bridge_log="$bridge_log_dir/$(date '+%Y%m%d-%H%M%S')-front-camera-bridge.log"
tmp_rviz="$(mktemp)"
bridge_pid=""

cleanup() {
  trap - EXIT INT TERM
  if [[ -n "$bridge_pid" ]]; then
    kill "$bridge_pid" >/dev/null 2>&1 || true
    wait "$bridge_pid" >/dev/null 2>&1 || true
  fi
  rm -f "$tmp_rviz"
}
trap cleanup EXIT INT TERM

python3 - <<'PY' "$rviz_template" "$tmp_rviz" "$ros_topic"
from pathlib import Path
import sys

template = Path(sys.argv[1]).read_text(encoding="utf-8")
Path(sys.argv[2]).write_text(template.replace("__IMAGE_TOPIC__", sys.argv[3]), encoding="utf-8")
PY

"$repo_root/scripts/go2_front_camera_bridge.sh" "${bridge_args[@]}" >"$bridge_log" 2>&1 &
bridge_pid="$!"
sleep 3

if ! kill -0 "$bridge_pid" >/dev/null 2>&1; then
  echo "[FAIL] El bridge de camara termino antes de abrir RViz. Log: $bridge_log" >&2
  sed -n '1,120p' "$bridge_log" >&2 || true
  exit 1
fi

echo "[PASS] Bridge de camara lanzado. Log: $bridge_log"
echo "[INFO] Topic ROS local: $ros_topic"
rviz2 -d "$tmp_rviz"
