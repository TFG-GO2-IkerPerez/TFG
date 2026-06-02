#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ros_topic="${TFG_GO2_FRONT_CAMERA_TOPIC:-/go2/front_camera/image_raw}"
external_topic="${TFG_GO2_EXTERNAL_CAMERA_TOPIC:-/image_raw}"
rviz_template="$repo_root/config/rviz/go2_front_camera.rviz"
bridge_log_dir="$repo_root/var/go2_camera"
bridge_args=()
preflight_args=()
explicit_mode="false"
preflight_has_interface="false"
preflight_has_ufw="false"

usage() {
  cat <<EOF
Uso:
  ./scripts/go2_front_camera_rviz.sh [opciones del bridge]

Ejemplos:
  ./scripts/go2_front_camera_rviz.sh --interface enp2s0
  ./scripts/go2_front_camera_rviz.sh --interface enp2s0 --mode rpc
  ./scripts/go2_front_camera_rviz.sh --external-topic /image_raw
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --interface|--host-cidr|--robot-ip|--domain|--timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para $1" >&2; exit 1; }
      preflight_args+=("$1" "$2")
      if [[ "$1" == "--interface" || "$1" == "--domain" ]]; then
        bridge_args+=("$1" "$2")
      fi
      if [[ "$1" == "--interface" ]]; then
        preflight_has_interface="true"
      fi
      shift 2
      ;;
    --auto|--no-host-cidr)
      preflight_args+=("$1")
      preflight_has_interface="true"
      shift
      ;;
    --open-ufw)
      preflight_args+=("$1")
      preflight_has_ufw="true"
      shift
      ;;
    --source-topic|--frame-id|--quality)
      [[ $# -ge 2 ]] || { echo "Falta valor para $1" >&2; exit 1; }
      bridge_args+=("$1" "$2")
      shift 2
      ;;
    --ros-topic)
      [[ $# -ge 2 ]] || { echo "Falta valor para --ros-topic" >&2; exit 1; }
      ros_topic="$2"
      bridge_args+=("$1" "$2")
      shift 2
      ;;
    --external-topic)
      [[ $# -ge 2 ]] || { echo "Falta valor para --external-topic" >&2; exit 1; }
      external_topic="$2"
      shift 2
      ;;
    --mode)
      [[ $# -ge 2 ]] || { echo "Falta valor para --mode" >&2; exit 1; }
      explicit_mode="true"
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

if [[ "$preflight_has_interface" != "true" ]]; then
  preflight_args=(--interface "${TFG_GO2_INTERFACE:-enp2s0}" "${preflight_args[@]}")
fi

if [[ "$preflight_has_ufw" != "true" ]]; then
  preflight_args=(--open-ufw "${preflight_args[@]}")
fi

if [[ "$explicit_mode" != "true" ]]; then
  bridge_args=(--mode rpc "${bridge_args[@]}")
fi

phase_msg="[INFO] Ejecutando preflight Go2: ${preflight_args[*]}"
echo "$phase_msg"
"$repo_root/scripts/preflight_go2_ethernet.sh" "${preflight_args[@]}"

# shellcheck disable=SC1091
source "$repo_root/scripts/source_unitree_go2_env.sh"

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

python3 - <<'PY' "$rviz_template" "$tmp_rviz" "$ros_topic" "$external_topic"
from pathlib import Path
import sys

template = Path(sys.argv[1]).read_text(encoding="utf-8")
rendered = template.replace("__IMAGE_TOPIC__", sys.argv[3]).replace("__EXTERNAL_IMAGE_TOPIC__", sys.argv[4])
Path(sys.argv[2]).write_text(rendered, encoding="utf-8")
PY

"$repo_root/scripts/go2_front_camera_bridge.sh" "${bridge_args[@]}" >"$bridge_log" 2>&1 &
bridge_pid="$!"
sleep 3

if ! kill -0 "$bridge_pid" >/dev/null 2>&1; then
  echo "[FAIL] El bridge de camara termino antes de abrir RViz. Log: $bridge_log" >&2
  sed -n '1,120p' "$bridge_log" >&2 || true
  exit 1
fi

if ! timeout -s INT 12 ros2 topic echo --once "$ros_topic" >/dev/null 2>&1; then
  echo "[FAIL] El bridge no llego a publicar una imagen util en $ros_topic. Log: $bridge_log" >&2
  sed -n '1,160p' "$bridge_log" >&2 || true
  exit 1
fi

echo "[PASS] Bridge de camara lanzado. Log: $bridge_log"
echo "[INFO] Topic ROS local: $ros_topic"
echo "[INFO] Topic externo configurado en RViz: $external_topic"
rviz2 -d "$tmp_rviz"
