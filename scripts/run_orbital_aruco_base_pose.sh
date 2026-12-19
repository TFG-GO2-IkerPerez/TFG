#!/usr/bin/env bash
set -euo pipefail

# Read-only external-camera pose candidate. This script never starts the Go2
# command bridge, publishes velocity, or changes TaskManager permissions.

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
bridge_root="$repo_root/ros2_ws/src/bridges/perception_bridge"
python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
config_path="${TFG_ORBITAL_ARUCO_PANEL_CONFIG:-}"
image_topic="${TFG_ORBITAL_ARUCO_IMAGE_TOPIC:-/tfg/orbital/color/image_raw}"
camera_info_topic="${TFG_ORBITAL_ARUCO_CAMERA_INFO_TOPIC:-/tfg/orbital/color/camera_info}"
min_markers="${TFG_ORBITAL_ARUCO_MIN_MARKERS:-2}"
max_translation_spread_m="${TFG_ORBITAL_ARUCO_MAX_TRANSLATION_SPREAD_M:-0.08}"
max_rotation_spread_deg="${TFG_ORBITAL_ARUCO_MAX_ROTATION_SPREAD_DEG:-5.0}"
max_age_s="${TFG_ORBITAL_ARUCO_MAX_AGE_S:-0.75}"
allow_vendor_base_frame="${TFG_ORBITAL_ARUCO_ALLOW_VENDOR_BASE_FRAME:-0}"
dry_run="no"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/run_orbital_aruco_base_pose.sh --config RUTA [opciones]

Opciones:
  --config RUTA                  JSON privado con panel ArUco rigido ya medido.
  --image-topic TOPIC            RGB de la D455 orbital.
  --camera-info-topic TOPIC      CameraInfo de la D455 orbital.
  --min-markers N                Minimo de marcadores concurrentes (>=2).
  --max-translation-spread M     Dispersion maxima entre candidatos en metros.
  --max-rotation-spread DEG      Dispersion maxima entre candidatos en grados.
  --max-age S                    Vigencia maxima de la pose candidata.
  --allow-vendor-base-frame      Opt-in explicito; por defecto prohibido.
  --dry-run                      Valida JSON y geometria sin importar ni iniciar ROS.

Contrato:
  El panel debe declarar enabled=true, al menos dos marcadores rigidos medidos,
  marker_T_base y un frame candidato no reservado, por ejemplo
  go2_orbital_base. La salida solo es /tf y
  /tfg/perception/orbital_base_pose_health; no concede autoridad de movimiento.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --config)
      config_path="${2:?Falta ruta de configuracion}"
      shift 2
      ;;
    --image-topic)
      image_topic="${2:?Falta topic RGB}"
      shift 2
      ;;
    --camera-info-topic)
      camera_info_topic="${2:?Falta topic CameraInfo}"
      shift 2
      ;;
    --min-markers)
      min_markers="${2:?Falta numero de marcadores}"
      shift 2
      ;;
    --max-translation-spread)
      max_translation_spread_m="${2:?Falta dispersion de traslacion}"
      shift 2
      ;;
    --max-rotation-spread)
      max_rotation_spread_deg="${2:?Falta dispersion de rotacion}"
      shift 2
      ;;
    --max-age)
      max_age_s="${2:?Falta vigencia}"
      shift 2
      ;;
    --allow-vendor-base-frame)
      allow_vendor_base_frame="1"
      shift
      ;;
    --dry-run)
      dry_run="yes"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Argumento no reconocido: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi
if [[ -z "$config_path" || ! -f "$config_path" ]]; then
  echo "[FAIL] --config debe apuntar a un JSON privado legible y medido." >&2
  exit 2
fi

validated_base_frame="$(
  PYTHONPATH="$bridge_root${PYTHONPATH:+:$PYTHONPATH}" "$python_bin" - \
    "$config_path" "$allow_vendor_base_frame" <<'PY'
from __future__ import annotations

import sys

from perception_bridge.orbital_aruco_base_pose_node import (
    load_orbital_aruco_panel_config,
    validate_output_base_frame,
)

panel = load_orbital_aruco_panel_config(sys.argv[1])
allow_vendor = sys.argv[2].strip().lower() in {"1", "true", "yes"}
print(validate_output_base_frame(panel.base_frame, allow_vendor_base_frame=allow_vendor))
PY
)" || {
  echo "[FAIL] El panel ArUco no es medido, habilitado o seguro para publicar." >&2
  exit 2
}

if [[ "$dry_run" == "yes" ]]; then
  printf '[PASS] Panel ArUco valido para candidato read-only: base_frame=%s\n' "$validated_base_frame"
  echo "[INFO] Dry-run: no se inicio ROS, no se publico TF y no se contacto al Go2."
  exit 0
fi

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

echo "[TFG] Iniciando pose ArUco orbital read-only en $validated_base_frame"
exec env \
  "PYTHONPATH=$bridge_root${PYTHONPATH:+:$PYTHONPATH}" \
  "$python_bin" -m perception_bridge.orbital_aruco_base_pose_node --ros-args \
  -p config.path:="$config_path" \
  -p topics.image:="$image_topic" \
  -p topics.camera_info:="$camera_info_topic" \
  -p consensus.min_markers:="$min_markers" \
  -p consensus.max_translation_spread_m:="$max_translation_spread_m" \
  -p consensus.max_rotation_spread_deg:="$max_rotation_spread_deg" \
  -p freshness.max_age_s:="$max_age_s" \
  -p allow_vendor_base_frame:="${allow_vendor_base_frame,,}"
