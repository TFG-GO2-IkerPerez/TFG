#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
timeout_seconds=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --timeout" >&2; exit 1; }
      timeout_seconds="$2"
      shift 2
      ;;
    -h|--help)
      echo "Uso: ./scripts/smoke_moveit_basic.sh [--timeout segundos]"
      echo "Por defecto usa TFG_MOVEIT_SMOKE_TIMEOUT=25. Usa 0 para dejarlo abierto."
      exit 0
      ;;
    *)
      echo "Argumento no reconocido: $1" >&2
      exit 1
      ;;
  esac
done

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

if [[ -z "$timeout_seconds" ]]; then
  timeout_seconds="${TFG_MOVEIT_SMOKE_TIMEOUT:-25}"
fi
if [[ "$timeout_seconds" == "0" ]]; then
  timeout_seconds=""
fi

cleanup_moveit_demo() {
  local patterns=(
    "moveit_ros_move_group/move_group"
    "moveit_resources_panda_moveit_config"
    "ros2_control_node"
    "spawner_panda"
    "spawner_joint_state_broadcaster"
  )
  local pattern
  for pattern in "${patterns[@]}"; do
    pkill -TERM -f "$pattern" >/dev/null 2>&1 || true
  done
  sleep 0.5
  for pattern in "${patterns[@]}"; do
    pkill -KILL -f "$pattern" >/dev/null 2>&1 || true
  done
}

trap cleanup_moveit_demo EXIT

if ! ros2 pkg prefix moveit_setup_assistant >/dev/null 2>&1; then
  echo "Falta el paquete moveit_setup_assistant. Ejecuta ./scripts/bootstrap_ubuntu_robotics_tools.sh" >&2
  exit 1
fi

if ros2 pkg prefix moveit_resources_panda_moveit_config >/dev/null 2>&1; then
  log_dir="$repo_root/var/moveit_logs"
  mkdir -p "$log_dir"
  log_file="$log_dir/$(date '+%Y%m%d-%H%M%S')-panda-demo.log"
  headless_session="false"
  if [[ -n "${SSH_CONNECTION:-}" || -n "${SSH_TTY:-}" ]]; then
    headless_session="true"
  elif [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
    headless_session="true"
  fi

  cmd=(ros2 launch moveit_resources_panda_moveit_config demo.launch.py)
  if [[ -n "$timeout_seconds" ]]; then
    cmd=(timeout --foreground -s TERM "$timeout_seconds" "${cmd[@]}")
  fi

  set +e
  "${cmd[@]}" 2>&1 | tee "$log_file"
  rc=${PIPESTATUS[0]}
  set -e

  if grep -q "You can start planning now" "$log_file"; then
    if [[ "$headless_session" == "true" ]]; then
      echo "[PASS] MoveIt Panda headless inicializado. Log: $log_file"
      exit 0
    fi
    if grep -q "process has died" "$log_file"; then
      echo "[FAIL] MoveIt inicializo, pero algun proceso murio. Log: $log_file" >&2
      exit 1
    fi
    echo "[PASS] MoveIt Panda inicializado. Log: $log_file"
    exit 0
  fi

  echo "[FAIL] MoveIt Panda no llego a estado de planificacion. Log: $log_file" >&2
  exit "$rc"
else
  echo "[PASS] MoveIt instalado. Demo Panda no instalado; abre el asistente con:"
  echo "  ros2 run moveit_setup_assistant moveit_setup_assistant"
fi
