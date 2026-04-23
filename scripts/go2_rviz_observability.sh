#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
rviz_config="$repo_root/config/rviz/go2_observability.rviz"
bridge_log_dir="$repo_root/var/go2_camera"
bridge_args=()
preflight_args=()
preflight_has_interface="false"
preflight_has_ufw="false"
camera_topic="${TFG_GO2_FRONT_CAMERA_TOPIC:-/go2/front_camera/image_raw}"

usage() {
  cat <<EOF
Uso:
  ./scripts/go2_rviz_observability.sh [opciones]

Abre RViz del Go2 con TF, odom, cloud y la camara frontal del robot
levantada en el host mediante bridge RPC.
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
    --quality|--frame-id|--ros-topic)
      [[ $# -ge 2 ]] || { echo "Falta valor para $1" >&2; exit 1; }
      if [[ "$1" == "--ros-topic" ]]; then
        camera_topic="$2"
      fi
      bridge_args+=("$1" "$2")
      shift 2
      ;;
    --mode)
      [[ $# -ge 2 ]] || { echo "Falta valor para --mode" >&2; exit 1; }
      bridge_args+=("$1" "$2")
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

if [[ "$preflight_has_interface" != "true" ]]; then
  default_interface="${TFG_GO2_INTERFACE:-enp2s0}"
  preflight_args=(--interface "$default_interface" "${preflight_args[@]}")
  bridge_args=(--interface "$default_interface" "${bridge_args[@]}")
fi

if [[ "$preflight_has_ufw" != "true" ]]; then
  preflight_args=(--open-ufw "${preflight_args[@]}")
fi

if [[ ! " ${bridge_args[*]} " =~ [[:space:]]--mode[[:space:]] ]]; then
  bridge_args=(--mode rpc "${bridge_args[@]}")
fi

echo "[INFO] Ejecutando preflight Go2: ${preflight_args[*]}"
"$repo_root/scripts/preflight_go2_ethernet.sh" "${preflight_args[@]}"

# shellcheck disable=SC1091
source "$repo_root/scripts/source_unitree_go2_env.sh"

if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  echo "[SKIP] No hay DISPLAY/WAYLAND_DISPLAY. Abre este script desde el escritorio Ubuntu local." >&2
  exit 2
fi

if [[ ! -f "$rviz_config" ]]; then
  echo "No existe la configuracion RViz: $rviz_config" >&2
  exit 1
fi

mkdir -p "$bridge_log_dir"
bridge_log="$bridge_log_dir/$(date '+%Y%m%d-%H%M%S')-go2-rviz-observability-bridge.log"
bridge_pid=""

cleanup() {
  trap - EXIT INT TERM
  if [[ -n "$bridge_pid" ]]; then
    kill "$bridge_pid" >/dev/null 2>&1 || true
    wait "$bridge_pid" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT INT TERM

"$repo_root/scripts/go2_front_camera_bridge.sh" "${bridge_args[@]}" >"$bridge_log" 2>&1 &
bridge_pid="$!"
sleep 3

if ! kill -0 "$bridge_pid" >/dev/null 2>&1; then
  echo "[FAIL] El bridge de camara termino antes de abrir RViz. Log: $bridge_log" >&2
  sed -n '1,120p' "$bridge_log" >&2 || true
  exit 1
fi

if ! timeout -s INT 12 ros2 topic echo --once "$camera_topic" >/dev/null 2>&1; then
  echo "[FAIL] El bridge no llego a publicar una imagen util en $camera_topic. Log: $bridge_log" >&2
  sed -n '1,160p' "$bridge_log" >&2 || true
  exit 1
fi

echo "[PASS] Bridge de camara Go2 activo. Log: $bridge_log"
echo "[INFO] Topic de imagen: $camera_topic"
exec rviz2 -d "$rviz_config"
