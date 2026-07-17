#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
interface="${TFG_GO2_INTERFACE:-}"
timeout_seconds="${TFG_GO2_OBSERVABILITY_TIMEOUT:-4}"
domain_id="${ROS_DOMAIN_ID:-0}"
require_telemetry="no"

usage() {
  cat <<EOF
Uso:
  ./scripts/probe_go2_observability.sh --interface enp2s0 [--timeout 4] [--domain 0] [--require-telemetry]

Ejecuta dos pruebas separadas en el host:
- ROS graph por CycloneDDS para /tf, /odom e /imu.
- DDS/SDK directo por CycloneDDS para sportmodestate, lowstate y video.

Con --require-telemetry falla si no llega ninguna muestra de estado, pose o IMU.
La camara por si sola no cuenta como telemetria de seguridad.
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
    --require-telemetry)
      require_telemetry="yes"
      shift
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

if [[ "$require_telemetry" == "yes" ]]; then
  if ! python3 - "$ros_log" "$dds_log" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path


ros_report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
dds_report = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))

ros_topics = ros_report.get("topics", {})
ros_state_topics = (
    "/utlidar/robot_odom",
    "/uslam/localization/odom",
    "/utlidar/imu",
)
ros_visible = [
    topic
    for topic in ros_state_topics
    if int((ros_topics.get(topic) or {}).get("messages", 0)) > 0
]

dds_channels = dds_report.get("channels", {})
dds_visible = [
    channel
    for channel in ("sport_mode_state", "low_state")
    if bool((dds_channels.get(channel) or {}).get("visible"))
]

if not ros_visible and not dds_visible:
    raise SystemExit(
        "sin muestras de telemetria Go2 por ROS ni DDS; arranque bloqueado"
    )

print(
    "[PASS] Telemetria Go2 recibida: "
    f"ROS={','.join(ros_visible) or 'ninguna'}; "
    f"DDS={','.join(dds_visible) or 'ninguna'}"
)
PY
  then
    echo "[FAIL] No hay telemetria de estado Go2 fresca. Revisa los informes anteriores." >&2
    exit 3
  fi
fi
