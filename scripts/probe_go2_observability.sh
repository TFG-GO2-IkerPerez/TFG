#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
interface="${TFG_GO2_INTERFACE:-}"
timeout_seconds="${TFG_GO2_OBSERVABILITY_TIMEOUT:-4}"
domain_id="${ROS_DOMAIN_ID:-0}"

usage() {
  cat <<EOF
Uso:
  ./scripts/probe_go2_observability.sh --interface enp2s0 [--timeout 4] [--domain 0]

Ejecuta dos pruebas separadas en el host:
- ROS graph por CycloneDDS para /tf, /odom e /imu.
- DDS/SDK directo por CycloneDDS para sportmodestate, lowstate y video.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --interface)
      [[ $# -ge 2 ]] || { echo "Falta valor para --interface" >&2; exit 1; }
      interface="$2"
      shift 2
      ;;
    --timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --timeout" >&2; exit 1; }
      timeout_seconds="$2"
      shift 2
      ;;
    --domain)
      [[ $# -ge 2 ]] || { echo "Falta valor para --domain" >&2; exit 1; }
      domain_id="$2"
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
  echo "Debes indicar --interface IFACE o exportar TFG_GO2_INTERFACE." >&2
  exit 1
fi

mkdir -p "$repo_root/var/go2_camera"
timestamp="$(date '+%Y%m%d-%H%M%S')"
ros_log="$repo_root/var/go2_camera/${timestamp}-ros-observability.json"
dds_log="$repo_root/var/go2_camera/${timestamp}-dds-observability.json"

phase() {
  printf '\n[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

phase "Probe ROS graph por CycloneDDS"
(
  # shellcheck disable=SC1091
  source "$repo_root/scripts/source_unitree_go2_env.sh"
  export ROS_DOMAIN_ID="$domain_id"
  python3 "$repo_root/tools/go2_observability_probe.py" --mode ros --timeout "$timeout_seconds"
) | tee "$ros_log"

phase "Probe DDS directo por CycloneDDS/Unitree SDK"
(
  # shellcheck disable=SC1091
  source "$repo_root/scripts/source_unitree_go2_env.sh"
  "$repo_root/.venv/bin/python" "$repo_root/tools/go2_observability_probe.py" --mode dds --interface "$interface" --domain "$domain_id" --timeout "$timeout_seconds"
) | tee "$dds_log"

phase "Resumen"
printf 'ROS log: %s\n' "$ros_log"
printf 'DDS log: %s\n' "$dds_log"
