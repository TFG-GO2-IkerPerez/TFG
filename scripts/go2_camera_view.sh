#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
image_topic="${TFG_GO2_IMAGE_TOPIC:-}"
discovery_timeout="${TFG_GO2_CAMERA_DISCOVERY_TIMEOUT:-12}"
view_timeout="${TFG_GO2_CAMERA_VIEW_TIMEOUT:-0}"

usage() {
  cat <<EOF
Uso:
  ./scripts/go2_camera_view.sh [--image-topic TOPIC] [--timeout segundos] [--view-timeout segundos]

Abre rqt_image_view sobre un topico de imagen ROS2 del Go2.
Si no pasas --image-topic, intenta elegir el primer sensor_msgs/msg/Image visible.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --image-topic)
      [[ $# -ge 2 ]] || { echo "Falta valor para --image-topic" >&2; exit 1; }
      image_topic="$2"
      shift 2
      ;;
    --timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --timeout" >&2; exit 1; }
      discovery_timeout="$2"
      shift 2
      ;;
    --view-timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --view-timeout" >&2; exit 1; }
      view_timeout="$2"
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

if [[ -z "$image_topic" ]]; then
  tmp_topics="$(mktemp)"
  trap 'rm -f "$tmp_topics"' EXIT
  set +e
  timeout -s INT -k 2 "$discovery_timeout" ros2 topic list -t >"$tmp_topics" 2>&1
  topics_rc=$?
  set -e
  if [[ "$topics_rc" -ne 0 ]]; then
    echo "[WARN] No se pudieron listar topicos de camara en ${discovery_timeout}s."
    sed -n '1,80p' "$tmp_topics" || true
    exit 2
  fi
  image_topic="$(awk '/sensor_msgs\/msg\/Image/{print $1; exit}' "$tmp_topics")"
fi

if [[ -z "$image_topic" ]]; then
  echo "[WARN] No se encontro ningun topico sensor_msgs/msg/Image."
  echo "Ejecuta: ./scripts/find_go2_camera_topics.sh"
  echo "Si el Go2 solo expone /frontvideostream, usa:"
  echo "  ./scripts/go2_front_camera_rviz.sh --interface enp2s0"
  exit 2
fi

echo "[PASS] Topico de imagen seleccionado: $image_topic"

if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  echo "[SKIP] No hay DISPLAY/WAYLAND_DISPLAY. Abre este script desde el escritorio Ubuntu local para ver la camara."
  echo "Comando local:"
  echo "  cd ~/TFG/TFG && ./scripts/go2_camera_view.sh --image-topic '$image_topic'"
  exit 0
fi

if ! ros2 pkg prefix rqt_image_view >/dev/null 2>&1; then
  echo "Falta rqt_image_view. Ejecuta ./scripts/bootstrap_ubuntu_robotics_tools.sh" >&2
  exit 1
fi

if [[ "$view_timeout" == "0" ]]; then
  exec ros2 run rqt_image_view rqt_image_view "$image_topic"
else
  timeout --foreground -s INT -k 2 "$view_timeout" ros2 run rqt_image_view rqt_image_view "$image_topic"
fi
