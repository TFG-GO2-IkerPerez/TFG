#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="$repo_root/.venv/bin/python"
cert_dir="${HOME}/TFG/certs/mobile_local"

if [[ ! -f "${cert_dir}/cert.pem" || ! -f "${cert_dir}/key.pem" ]]; then
  echo "Faltan certificados en ${cert_dir}. Ejecuta primero ./scripts/generate_https_certs_wsl.sh" >&2
  exit 1
fi

export PYTHONPATH="$repo_root/tfg_ws/src/intent_parser:$repo_root/tfg_ws/src/safety_supervisor:$repo_root/tfg_ws/src/mock_hw:$repo_root/tfg_ws/src/task_manager:$repo_root/tfg_ws/src/voice_gateway"
export VOICE_GATEWAY_TRANSCRIBER="${VOICE_GATEWAY_TRANSCRIBER:-mock}"
export VOICE_GATEWAY_ACTIVITY_ROOT="${VOICE_GATEWAY_ACTIVITY_ROOT:-/mnt/c/TFG/var/voice_gateway_activity}"
mkdir -p "$VOICE_GATEWAY_ACTIVITY_ROOT"

if [[ "${VOICE_GATEWAY_USE_ROS_ORCHESTRATOR:-0}" == "1" ]]; then
  export ROS_AUTOMATIC_DISCOVERY_RANGE="${ROS_AUTOMATIC_DISCOVERY_RANGE:-LOCALHOST}"
  export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_fastrtps_cpp}"
  AMENT_TRACE_SETUP_FILES="${AMENT_TRACE_SETUP_FILES:-}"
  set +u
  source /opt/ros/jazzy/setup.bash
  source "$repo_root/tfg_ws/install/setup.bash"
  set -u
  export PYTHONPATH="$repo_root/tfg_ws/src/intent_parser:$repo_root/tfg_ws/src/safety_supervisor:$repo_root/tfg_ws/src/mock_hw:$repo_root/tfg_ws/src/task_manager:$repo_root/tfg_ws/src/voice_gateway${PYTHONPATH:+:$PYTHONPATH}"
fi

"$python_bin" -m uvicorn \
  voice_gateway.app:app \
  --host 0.0.0.0 \
  --port 8443 \
  --ssl-keyfile "${cert_dir}/key.pem" \
  --ssl-certfile "${cert_dir}/cert.pem"
