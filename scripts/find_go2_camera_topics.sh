#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
timeout_seconds="${TFG_GO2_CAMERA_DISCOVERY_TIMEOUT:-12}"

usage() {
  cat <<EOF
Uso:
  ./scripts/find_go2_camera_topics.sh [--timeout segundos]

Lista topicos ROS2 de imagen/camara visibles desde el entorno Go2 real.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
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
source "$repo_root/scripts/source_unitree_go2_env.sh"

log_dir="$repo_root/var/go2_ethernet_logs"
mkdir -p "$log_dir"
topics_log="$log_dir/go2_camera_topics_$(date '+%Y%m%d-%H%M%S').log"

set +e
timeout -s INT -k 2 "$timeout_seconds" ros2 topic list -t >"$topics_log" 2>&1
topics_rc=$?
set -e

echo "[INFO] Log: $topics_log"

if [[ "$topics_rc" -ne 0 ]]; then
  echo "[WARN] No se pudo listar topicos ROS2 en ${timeout_seconds}s."
  sed -n '1,80p' "$topics_log" || true
  exit 2
fi

raw_images="$(awk '/sensor_msgs\/msg\/Image/{print $1}' "$topics_log" || true)"
compressed_images="$(awk '/sensor_msgs\/msg\/CompressedImage/{print $1}' "$topics_log" || true)"
camera_infos="$(awk '/sensor_msgs\/msg\/CameraInfo/{print $1}' "$topics_log" || true)"

echo
echo "[INFO] Topicos de imagen sin comprimir:"
if [[ -n "$raw_images" ]]; then
  printf '%s\n' "$raw_images"
else
  echo "(ninguno)"
fi

echo
echo "[INFO] Topicos de imagen comprimida:"
if [[ -n "$compressed_images" ]]; then
  printf '%s\n' "$compressed_images"
else
  echo "(ninguno)"
fi

echo
echo "[INFO] Topicos CameraInfo:"
if [[ -n "$camera_infos" ]]; then
  printf '%s\n' "$camera_infos"
else
  echo "(ninguno)"
fi

first_image="$(printf '%s\n' "$raw_images" | sed -n '1p')"
first_info="$(printf '%s\n' "$camera_infos" | sed -n '1p')"

if [[ -n "$first_image" ]]; then
  echo
  echo "[PASS] Candidato principal de imagen: $first_image"
  if [[ -n "$first_info" ]]; then
    echo "[PASS] Candidato principal CameraInfo: $first_info"
  else
    first_info="/camera_info"
    echo "[WARN] No se encontro CameraInfo; se usara fallback: $first_info"
  fi
  cat <<EOF

Comando para visor:
  ./scripts/go2_camera_view.sh --image-topic "$first_image"

Comando para ArUco:
  ./scripts/smoke_aruco_basic.sh --image-topic "$first_image" --camera-info-topic "$first_info" --view --timeout 300
EOF
  exit 0
fi

if [[ -n "$compressed_images" ]]; then
  echo
  echo "[WARN] Solo se han visto imagenes comprimidas. rqt puede verlas, pero aruco_ros necesita sensor_msgs/msg/Image sin comprimir."
  echo "Si el Go2 no publica sensor_msgs/msg/Image, prueba el bridge host-only:"
  echo "  ./scripts/go2_front_camera_rviz.sh --interface enp2s0"
  exit 3
fi

echo
echo "[WARN] No se han visto topicos de camara. Si el ping al Go2 funciona, prueba el bridge host-only de camara frontal:"
echo "  ./scripts/bootstrap_go2_camera_host.sh"
echo "  ./scripts/go2_front_camera_rviz.sh --interface enp2s0"
exit 2
