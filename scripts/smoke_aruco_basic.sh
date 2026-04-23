#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
camera_device=""
timeout_seconds=""
show_marker="false"

usage() {
  cat <<EOF
Uso:
  ./scripts/smoke_aruco_basic.sh [--show-marker] [--camera /dev/video0] [--timeout segundos]

Sin --camera prepara marcadores de ejemplo en var/aruco_examples/.
Con --camera arranca usb_cam + aruco_ros sobre /image_raw y /camera_info.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --show-marker)
      show_marker="true"
      shift
      ;;
    --camera)
      [[ $# -ge 2 ]] || { echo "Falta valor para --camera" >&2; exit 1; }
      camera_device="$2"
      shift 2
      ;;
    --timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --timeout" >&2; exit 1; }
      timeout_seconds="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Argumento no reconocido: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

if ! ros2 pkg prefix aruco_ros >/dev/null 2>&1; then
  echo "Falta aruco_ros. Ejecuta ./scripts/bootstrap_ubuntu_robotics_tools.sh" >&2
  exit 1
fi

example_dir="$repo_root/var/aruco_examples"
mkdir -p "$example_dir"
cp /opt/ros/humble/share/aruco_ros/etc/marker26_5cm.jpg "$example_dir/" 2>/dev/null || true
cp /opt/ros/humble/share/aruco_ros/etc/marker582_5cm.jpg "$example_dir/" 2>/dev/null || true

echo "[PASS] Marcadores ArUco preparados en: $example_dir"

if [[ "$show_marker" == "true" ]]; then
  xdg-open "$example_dir/marker26_5cm.jpg" >/dev/null 2>&1 || true
fi

if [[ -z "$camera_device" ]]; then
  exit 0
fi

if [[ ! -e "$camera_device" ]]; then
  echo "No existe la camara: $camera_device" >&2
  exit 1
fi

if ! ros2 pkg prefix usb_cam >/dev/null 2>&1; then
  echo "Falta usb_cam. Ejecuta ./scripts/bootstrap_ubuntu_robotics_tools.sh" >&2
  exit 1
fi

log_dir="$repo_root/var/aruco_examples"
timestamp="$(date '+%Y%m%d-%H%M%S')"
log_file="$log_dir/${timestamp}-aruco-camera.log"

run_stack() {
  ros2 run usb_cam usb_cam_node_exe --ros-args \
    -p video_device:="$camera_device" \
    -r /image_raw:=/image_raw \
    -r /camera_info:=/camera_info >>"$log_file" 2>&1 &
  cam_pid="$!"

  ros2 run aruco_ros single --ros-args \
    -p image_is_rectified:=false \
    -p marker_size:=0.05 \
    -p marker_id:=26 \
    -p reference_frame:=camera_link \
    -p camera_frame:=camera_link \
    -p marker_frame:=aruco_marker_26 \
    -r /image:=/image_raw \
    -r /camera_info:=/camera_info >>"$log_file" 2>&1 &
  aruco_pid="$!"

  trap 'kill "$cam_pid" "$aruco_pid" >/dev/null 2>&1 || true' EXIT
  wait
}

echo "[INFO] Arrancando ArUco camera smoke. Log: $log_file"
if [[ -n "$timeout_seconds" ]]; then
  timeout --foreground -s INT "$timeout_seconds" bash -c "$(declare -f run_stack); run_stack"
else
  run_stack
fi
