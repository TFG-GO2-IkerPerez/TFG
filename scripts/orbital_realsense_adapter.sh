#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
config_file="$repo_root/config/lab/orbital_realsense_d455.yaml"
selector="${TFG_ORBITAL_REALSENSE_SELECTOR:-}"
private_config="${TFG_ORBITAL_REALSENSE_PRIVATE_CONFIG:-}"
dry_run="false"
camera_name="${TFG_ORBITAL_CAMERA_NAME:-orbital}"
camera_namespace="${TFG_ORBITAL_CAMERA_NAMESPACE:-tfg}"
selector_mode="explicit"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/orbital_realsense_adapter.sh

Arranca exclusivamente el driver oficial ROS Humble realsense2_camera con el
perfil host-only D455 1280x720@15. No publica comandos de movimiento ni llama a
ningun topico de control.

Publica por defecto bajo /tfg/orbital. Se puede cambiar de forma explicita con
TFG_ORBITAL_CAMERA_NAMESPACE y TFG_ORBITAL_CAMERA_NAME.

Selector de camara (no se versiona):
  - TFG_ORBITAL_REALSENSE_SELECTOR: selector/serial de la D455.
  - TFG_ORBITAL_REALSENSE_PRIVATE_CONFIG: JSON privado con {"selector":"..."}.
  - Sin selector solo se permite arrancar si el host detecta exactamente una
    RealSense D455/D455F. Con cero o varias camaras se bloquea.

Opciones:
  --config RUTA   YAML de parametros del driver (por defecto, perfil D455 aislado).
  --dry-run       Verifica driver y selector sin iniciar ROS.
  -h, --help      Muestra esta ayuda.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --config)
      [[ $# -ge 2 ]] || { echo "Falta valor para --config" >&2; exit 2; }
      config_file="$2"
      shift 2
      ;;
    --dry-run)
      dry_run="true"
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

if [[ -n "$private_config" ]]; then
  [[ -r "$private_config" ]] || { echo "No se puede leer TFG_ORBITAL_REALSENSE_PRIVATE_CONFIG" >&2; exit 2; }
  private_selector="$(python3 - "$private_config" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as source:
    payload = json.load(source)
value = payload.get("selector") if isinstance(payload, dict) else None
if not isinstance(value, str) or not value.strip():
    raise SystemExit("private config must contain a non-empty selector")
print(value.strip())
PY
)"
  selector="$private_selector"
fi

if [[ -z "$selector" ]]; then
  if ! command -v rs-enumerate-devices >/dev/null 2>&1; then
    echo "No hay selector y rs-enumerate-devices no esta disponible para verificar una D455 unica." >&2
    exit 2
  fi
  device_lines="$(rs-enumerate-devices -s 2>/dev/null | awk 'NR > 1 && NF')"
  device_count="$(printf '%s\n' "$device_lines" | awk 'NF {count++} END {print count+0}')"
  if [[ "$device_count" != "1" ]] || [[ "$device_lines" != *"RealSense D455"* ]]; then
    echo "La seleccion automatica exige exactamente una RealSense D455/D455F; detectadas: $device_count." >&2
    exit 2
  fi
  selector_mode="single_d455_auto"
fi
[[ -r "$config_file" ]] || { echo "No se puede leer el config: $config_file" >&2; exit 2; }

if ! command -v ros2 >/dev/null 2>&1 && [[ -f /opt/ros/humble/setup.bash ]]; then
  # shellcheck disable=SC1091
  source /opt/ros/humble/setup.bash
fi
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_cyclonedds_cpp}"
export ROS_LOCALHOST_ONLY="${ROS_LOCALHOST_ONLY:-0}"

python3 "$repo_root/tools/orbital_realsense_probe.py" --detect-only --require-driver

if [[ "$dry_run" == "true" ]]; then
  printf '{"schema":"tfg.orbital-realsense-adapter.v1","host_only":true,"status":"ready","selector_mode":"%s"}\n' "$selector_mode"
  exit 0
fi

launch_args=(
  launch realsense2_camera rs_launch.py
  "config_file:=$config_file"
  "camera_namespace:=$camera_namespace"
  "camera_name:=$camera_name"
)
if [[ -n "$selector" ]]; then
  launch_args+=("serial_no:='_${selector#_}'")
fi
exec ros2 "${launch_args[@]}"
