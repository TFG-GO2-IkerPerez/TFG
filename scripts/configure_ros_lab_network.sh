#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
interface=""
domain_id="${ROS_DOMAIN_ID:-0}"
output="$HOME/.config/tfg/cyclonedds-lab.xml"
env_file="${TFG_ROS_LAB_ENV:-$HOME/.config/tfg/ros_lab.env}"

usage() {
  cat <<EOF
Uso:
  ./scripts/configure_ros_lab_network.sh [--auto|--interface IFACE] [--domain ID] [--output PATH]

Genera un perfil CycloneDDS para laboratorio/red real y un env file en:
  $env_file
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --auto)
      interface="$(ip route show default 2>/dev/null | awk '{print $5; exit}')"
      shift
      ;;
    --interface)
      [[ $# -ge 2 ]] || { echo "Falta valor para --interface" >&2; exit 1; }
      interface="$2"
      shift 2
      ;;
    --domain)
      [[ $# -ge 2 ]] || { echo "Falta valor para --domain" >&2; exit 1; }
      domain_id="$2"
      shift 2
      ;;
    --output)
      [[ $# -ge 2 ]] || { echo "Falta valor para --output" >&2; exit 1; }
      output="$2"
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

if [[ -z "$interface" ]]; then
  echo "No se ha indicado interfaz. Usa --auto o --interface <iface>." >&2
  exit 1
fi

if ! ip link show "$interface" >/dev/null 2>&1; then
  echo "La interfaz no existe: $interface" >&2
  ip -brief link >&2 || true
  exit 1
fi

if [[ ! "$domain_id" =~ ^[0-9]+$ ]] || (( domain_id < 0 || domain_id > 232 )); then
  echo "ROS_DOMAIN_ID debe ser un entero entre 0 y 232: $domain_id" >&2
  exit 1
fi

mkdir -p "$(dirname "$output")" "$(dirname "$env_file")"
python3 "$repo_root/tools/network/render_cyclonedds_config.py" \
  --interface "$interface" \
  --output "$output" \
  --overwrite

cyclonedds_uri="$(python3 - <<'PY' "$output"
from pathlib import Path
import sys
print(Path(sys.argv[1]).expanduser().resolve().as_uri())
PY
)"

{
  printf 'export TFG_GO2_INTERFACE=%q\n' "$interface"
  printf 'export ROS_DOMAIN_ID=%q\n' "$domain_id"
  printf 'export RMW_IMPLEMENTATION=%q\n' "rmw_cyclonedds_cpp"
  printf 'export CYCLONEDDS_URI=%q\n' "$cyclonedds_uri"
  printf '%s\n' 'unset ROS_LOCALHOST_ONLY'
} >"$env_file"

cat <<EOF
[PASS] Perfil DDS de laboratorio generado
Interfaz:       $interface
ROS_DOMAIN_ID:  $domain_id
CYCLONEDDS_URI: $cyclonedds_uri
Env file:       $env_file

Uso:
  source ./scripts/source_ros_lab_env.sh
  ./scripts/doctor_ros_lab_network.sh
EOF
