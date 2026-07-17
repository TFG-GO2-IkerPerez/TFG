#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
pointer="$repo_root/var/go2_lab_capture/static_decoded_bag_latest.txt"
output="$repo_root/var/go2_lab_capture/static_observability_analysis_latest.json"
bag=""

usage() {
  cat <<EOF
Uso:
  ./scripts/analyze_go2_offline_capture.sh [BAG] [--output RUTA]

Analiza una rosbag Go2 ya capturada. No inicializa rclpy, no se une al grafo
DDS, no abre red, no publica y no incluye el serial LowState en el informe.
Sin BAG usa: $pointer
Salida por defecto: $output
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --output) output="${2:?Falta ruta de salida}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    -*) echo "Argumento no reconocido: $1" >&2; usage >&2; exit 2 ;;
    *)
      [[ -z "$bag" ]] || { echo "Solo se admite una ruta BAG." >&2; exit 2; }
      bag="$1"
      shift
      ;;
  esac
done

if [[ -z "$bag" ]]; then
  [[ -s "$pointer" ]] || { echo "[FAIL] Falta el puntero privado: $pointer" >&2; exit 1; }
  bag="$(<"$pointer")"
fi
[[ "$bag" == /* ]] || bag="$repo_root/$bag"
[[ "$output" == /* ]] || output="$repo_root/$output"

for variable_name in \
  TFG_GO2_REAL_MOTION_ENABLE \
  TFG_GO2_REAL_NAV_ENABLE \
  TFG_GO2_REAL_ARM_ENABLE \
  TFG_GO2_REAL_FULL_ENABLE \
  TFG_GO2_ALLOW_SUPERVISED_PUBLISH \
  TFG_GO2_BRIDGE_ARMED; do
  value="${!variable_name-}"
  case "${value,,}" in
    ""|0|false|no|off) ;;
    *) echo "[FAIL] El analisis offline exige $variable_name=0/false/off." >&2; exit 2 ;;
  esac
done

# Source only local type support. The analyzer opens rosbag2 storage directly
# and deliberately never initializes a ROS context.
restore_nounset="no"
case "$-" in *u*) restore_nounset="yes"; set +u ;; esac
# shellcheck disable=SC1091
source /opt/ros/humble/setup.bash
unitree_setup="$repo_root/.deps/unitree/unitree_ros2/cyclonedds_ws/install/setup.bash"
[[ -f "$unitree_setup" ]] || { echo "[FAIL] Falta overlay Unitree: $unitree_setup" >&2; exit 1; }
# shellcheck disable=SC1090
source "$unitree_setup"
# shellcheck disable=SC1091
source "$repo_root/ros2_ws/install/setup.bash"
[[ "$restore_nounset" != "yes" ]] || set -u

# Defense in depth: imports only need local type support. Even an accidental ROS
# context would remain isolated from hardware and from the default DDS domain.
unset CYCLONEDDS_URI
export ROS_LOCALHOST_ONLY=1
export ROS_DOMAIN_ID=231

python3 "$repo_root/tools/analyze_go2_observability_bag.py" \
  "$bag" \
  --contract "$repo_root/config/lab/go2_real_adapter_contract.json" \
  --output "$output" \
  >/dev/null

echo "[PASS] Analisis Go2 offline: $output"
