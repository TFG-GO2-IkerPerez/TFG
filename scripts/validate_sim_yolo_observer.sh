#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
runtime_link="$repo_root/var/voice_nav2_demo/latest"

if [[ ! -e "$runtime_link" ]]; then
  echo "[FAIL] No hay una simulacion activa registrada en $runtime_link." >&2
  echo "Inicia la simulacion con el Centro de Control y repite este comando." >&2
  exit 2
fi

runtime_dir="$(readlink -f "$runtime_link")"
runtime_env="$runtime_dir/runtime.env"
if [[ ! -s "$runtime_env" ]]; then
  echo "[FAIL] Falta el entorno de la simulacion activa: $runtime_env" >&2
  exit 2
fi

# Los setup scripts de ROS Humble consultan variables opcionales sin expansion
# defensiva. Desactivar nounset solo durante su carga evita un falso fallo sin
# relajar el resto de este gate.
set +u
# shellcheck disable=SC1091
source /opt/ros/humble/setup.bash
if [[ ! -s "$repo_root/ros2_ws/install/setup.bash" ]]; then
  set -u
  echo "[FAIL] Falta el overlay ROS compilado: ros2_ws/install/setup.bash" >&2
  exit 2
fi
# shellcheck disable=SC1091
source "$repo_root/ros2_ws/install/setup.bash"
set -u

# Ignore inherited values from an older shell. The active runtime file is the
# only authority for this validation process.
unset TFG_SIM_ROS_LOCALHOST_ONLY TFG_SIM_ROS_DOMAIN_ID TFG_SIM_CYCLONEDDS_URI
export TFG_ACTIVE_SIMULATION_ENV="$runtime_env"
# shellcheck disable=SC1091
source "$repo_root/scripts/source_active_simulation_env.sh"

if [[ "${ROS_LOCALHOST_ONLY:-}" != "1" ]]; then
  echo "[FAIL] La simulacion activa no esta aislada con ROS_LOCALHOST_ONLY=1." >&2
  exit 2
fi
if [[ "${TFG_SIM_YOLO_OBSERVER_STATUS:-}" != "ready_2d" ]]; then
  echo "[FAIL] YOLO no esta listo en esta simulacion: ${TFG_SIM_YOLO_OBSERVER_STATUS:-unknown}." >&2
  exit 1
fi

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
snapshot="$runtime_dir/yolo_observer_snapshot-$stamp.json"
report="$runtime_dir/yolo_observer_validation-$stamp.json"

exec /usr/bin/python3 "$repo_root/tools/validate_sim_yolo_observer.py" \
  --ros \
  --annotated required \
  --require-detections \
  --max-age-seconds 3 \
  --timeout-seconds 20 \
  --snapshot-output "$snapshot" \
  --output "$report" \
  "$@"
