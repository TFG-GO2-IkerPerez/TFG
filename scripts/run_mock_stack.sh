#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose_file="$repo_root/compose/compose.yaml"
backend="mock"

usage() {
  cat <<'EOF'
Uso:
  bash ./scripts/run_mock_stack.sh [--backend mock|whisper|openai]

Levanta ros-mock-stack y el voice_gateway elegido para la demo visual.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --backend)
      backend="${2:?Falta backend}"
      shift 2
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

export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="${VOICE_GATEWAY_USE_ROS_ORCHESTRATOR:-1}"

case "$backend" in
  mock)
    profile_name="sim"
    gateway_service="voice-gateway-mock"
    export VOICE_GATEWAY_TRANSCRIBER="mock"
    ;;
  whisper)
    profile_name="asr-whisper"
    gateway_service="voice-gateway-whisper"
    export VOICE_GATEWAY_TRANSCRIBER="faster_whisper"
    ;;
  openai)
    profile_name="asr-openai"
    gateway_service="voice-gateway-openai"
    export VOICE_GATEWAY_TRANSCRIBER="openai"
    if [[ -z "${OPENAI_API_KEY:-}" ]]; then
      echo "OPENAI_API_KEY no esta configurado. Usa --backend mock, --backend whisper o exporta OPENAI_API_KEY." >&2
      exit 2
    fi
    ;;
  *)
    echo "Backend no soportado: $backend" >&2
    usage >&2
    exit 2
    ;;
esac

wait_ros_mock_workspace_ready() {
  local deadline=$((SECONDS + 180))
  while (( SECONDS < deadline )); do
    if docker compose -f "$compose_file" exec -T ros-mock-stack bash -lc "test -f /opt/tfg_ws/install/setup.bash" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done

  echo "ros-mock-stack no termino de preparar /opt/tfg_ws/install/setup.bash dentro del tiempo esperado." >&2
  return 1
}

wait_ros_mock_service_ready() {
  local service_name="${1:-/hri/submit_high_level_command}"
  local deadline=$((SECONDS + 180))
  while (( SECONDS < deadline )); do
    if docker compose -f "$compose_file" exec -T ros-mock-stack bash -lc "source /opt/ros/humble/setup.bash && if [ -f /opt/tfg_ws/install/setup.bash ]; then source /opt/tfg_ws/install/setup.bash; fi && ros2 service list | grep -Fx '$service_name'" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done

  echo "ros-mock-stack no expuso el servicio $service_name dentro del tiempo esperado." >&2
  return 1
}

wait_http_ready() {
  local url="${1:-http://127.0.0.1:8000/api/health}"
  local deadline=$((SECONDS + 120))
  while (( SECONDS < deadline )); do
    if curl -fsS "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done

  echo "voice_gateway no respondio en $url dentro del tiempo esperado." >&2
  return 1
}

bash "$repo_root/scripts/down_tfg_stack.sh" >/dev/null 2>&1 || true
bash "$repo_root/scripts/build_docker_stack.sh"
docker compose -f "$compose_file" --profile "$profile_name" up -d ros-mock-stack
wait_ros_mock_workspace_ready
wait_ros_mock_service_ready "/hri/submit_high_level_command"
docker compose -f "$compose_file" --profile "$profile_name" up -d "$gateway_service"
wait_http_ready
docker compose -f "$compose_file" ps

echo "Stack de demo levantado en Docker."
echo "Backend de voz: $backend"
echo "Gateway: http://127.0.0.1:8000"
echo "Escenarios: bash ./scripts/run_mock_scenarios.sh"
echo "Parar: ./scripts/down_tfg_stack.sh"
