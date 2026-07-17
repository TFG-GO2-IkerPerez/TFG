#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
contract="$repo_root/config/lab/go2_real_adapter_contract.json"
bag_path=""
domain_id="${TFG_GO2_OFFLINE_DOMAIN_ID:-231}"
rate="1.0"
dry_run="no"
loop="no"
tmp_topics=""

cleanup() {
  [[ -z "$tmp_topics" || ! -f "$tmp_topics" ]] || rm -f "$tmp_topics"
}
trap cleanup EXIT

usage() {
  cat <<EOF
Uso:
  ./scripts/replay_go2_observability_offline.sh [BAG] [opciones]

Opciones:
  --domain ID   Dominio ROS aislado, entre 1 y 232. Default: $domain_id
  --rate N      Velocidad de replay positiva. Default: $rate
  --loop        Repite la evidencia hasta Ctrl+C.
  --dry-run     Valida contrato, tipos y aislamiento sin publicar la rosbag.

Sin BAG usa el puntero privado var/go2_lab_capture/static_decoded_bag_latest.txt.
El replay fuerza ROS_LOCALHOST_ONLY=1, elimina CYCLONEDDS_URI y rechaza cualquier
topic que no pertenezca a la lista blanca read-only del contrato Go2.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain) domain_id="${2:?Falta dominio}"; shift 2 ;;
    --rate) rate="${2:?Falta velocidad}"; shift 2 ;;
    --loop) loop="yes"; shift ;;
    --dry-run) dry_run="yes"; shift ;;
    -h|--help) usage; exit 0 ;;
    -*) echo "Argumento no reconocido: $1" >&2; usage >&2; exit 2 ;;
    *)
      [[ -z "$bag_path" ]] || { echo "Solo se admite una ruta BAG." >&2; exit 2; }
      bag_path="$1"
      shift
      ;;
  esac
done

if [[ -z "$bag_path" ]]; then
  pointer="$repo_root/var/go2_lab_capture/static_decoded_bag_latest.txt"
  [[ -s "$pointer" ]] || { echo "[FAIL] Falta BAG y puntero privado: $pointer" >&2; exit 1; }
  bag_path="$(<"$pointer")"
fi
if [[ "$bag_path" != /* ]]; then
  bag_path="$repo_root/$bag_path"
fi
if [[ ! "$domain_id" =~ ^[0-9]{1,3}$ ]] || ((10#$domain_id < 1 || 10#$domain_id > 232)); then
  echo "[FAIL] --domain debe estar entre 1 y 232; el dominio 0 no se usa para replay." >&2
  exit 2
fi
if ! [[ "$rate" =~ ^([0-9]+([.][0-9]*)?|[.][0-9]+)$ ]] || ! awk -v value="$rate" 'BEGIN { exit !(value > 0) }'; then
  echo "[FAIL] --rate debe ser un numero positivo." >&2
  exit 2
fi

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
    *) echo "[FAIL] Replay offline exige $variable_name=0/false/off." >&2; exit 2 ;;
  esac
done

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
[[ -x "$python_bin" ]] || python_bin="python3"
tmp_topics="$(mktemp "${TMPDIR:-/tmp}/tfg-go2-offline-topics.XXXXXX")"
"$python_bin" "$repo_root/tools/validate_go2_observability_bag.py" \
  "$bag_path" \
  --contract "$contract" \
  --topics-output "$tmp_topics"

# Carga ROS y los tipos Unitree sin heredar la configuracion Ethernet del lab.
# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"
unitree_setup="${TFG_UNITREE_ROS2_SETUP:-$repo_root/.deps/unitree/unitree_ros2/cyclonedds_ws/install/setup.bash}"
[[ -f "$unitree_setup" ]] || { echo "[FAIL] Falta overlay Unitree: $unitree_setup" >&2; exit 1; }
restore_nounset="no"
case "$-" in *u*) restore_nounset="yes"; set +u ;; esac
# shellcheck disable=SC1090
source "$unitree_setup"
[[ "$restore_nounset" != "yes" ]] || set -u

unset CYCLONEDDS_URI
export ROS_LOCALHOST_ONLY=1
export ROS_DOMAIN_ID="$((10#$domain_id))"
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp

mapfile -t active_topics <"$tmp_topics"
for required_type in unitree_go/msg/LowState unitree_go/msg/SportModeState unitree_go/msg/LidarState; do
  if ! ros2 interface show "$required_type" >/dev/null 2>&1; then
    echo "[FAIL] El overlay offline no resuelve $required_type." >&2
    exit 1
  fi
done

printf '[PASS] Replay Go2 validado: loopback=1 domain=%s topics=%s rate=%s.\n' \
  "$ROS_DOMAIN_ID" "${#active_topics[@]}" "$rate"
printf '  %s\n' "${active_topics[@]}"
if [[ "$dry_run" == "yes" ]]; then
  echo "[PASS] Dry-run: no se publico ningun topic."
  exit 0
fi

play_args=("$bag_path" --rate "$rate" --topics "${active_topics[@]}")
[[ "$loop" != "yes" ]] || play_args+=(--loop)
exec ros2 bag play "${play_args[@]}"
