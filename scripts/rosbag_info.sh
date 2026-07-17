#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

usage() {
  cat <<EOF
Uso:
  ./scripts/rosbag_info.sh <ruta-a-bag>

Inspecciona metadatos y topicos de una rosbag sin reproducirla ni publicar ROS.
El ROS_DOMAIN_ID heredado se conserva para la consulta: ${ROS_DOMAIN_ID:-0}

Flujo operativo:
  1. Inspecciona primero esta salida y confirma topicos, tipos y duracion.
  2. Para reproducir, usa ./scripts/rosbag_play.sh <ruta-a-bag> en simulacion
     o en un ROS_DOMAIN_ID aislado; no lo reproduzcas contra un Go2 real.
  3. Conserva la bag original y registra la ruta en la evidencia de la sesion.
EOF
}

if [[ $# == 1 && ( "$1" == "-h" || "$1" == "--help" ) ]]; then
  usage
  exit 0
fi

if [[ $# -ne 1 ]]; then
  usage >&2
  exit 2
fi

bag_path="$1"
resolved_bag_path="$bag_path"
if [[ ! -d "$resolved_bag_path" && -d "$repo_root/$bag_path" ]]; then
  resolved_bag_path="$repo_root/$bag_path"
fi

if [[ ! -d "$resolved_bag_path" ]]; then
  echo "No existe la bag: $bag_path" >&2
  exit 1
fi

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"
domain_id="${ROS_DOMAIN_ID:-0}"
if [[ ! "$domain_id" =~ ^[0-9]{1,3}$ ]] || ((10#$domain_id > 232)); then
  echo "ROS_DOMAIN_ID debe ser un entero entre 0 y 232: $domain_id" >&2
  exit 2
fi
export ROS_DOMAIN_ID="$((10#$domain_id))"

if ! ros2 bag info "$resolved_bag_path"; then
  echo "No se pudo inspeccionar la bag: $resolved_bag_path" >&2
  exit 1
fi

cat <<EOF

[INFO] Inspeccion completada sin reproducir ni publicar topicos.
[INFO] Para replay aislado: ROS_DOMAIN_ID=$ROS_DOMAIN_ID ./scripts/rosbag_play.sh "$resolved_bag_path"
EOF
