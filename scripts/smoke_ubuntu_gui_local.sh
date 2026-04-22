#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
timeout_seconds=8
run_rviz="true"
run_gazebo="true"

usage() {
  cat <<EOF
Uso:
  ./scripts/smoke_ubuntu_gui_local.sh [--timeout segundos] [--skip-rviz] [--skip-gazebo]

Requiere una sesion grafica local en Ubuntu nativo.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --timeout" >&2; exit 1; }
      timeout_seconds="$2"
      shift 2
      ;;
    --skip-rviz)
      run_rviz="false"
      shift
      ;;
    --skip-gazebo)
      run_gazebo="false"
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

if [[ -n "${SSH_CONNECTION:-}" || -n "${SSH_TTY:-}" ]]; then
  echo "Este smoke es solo para una sesion grafica local; no lo lances por SSH." >&2
  exit 1
fi

if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  echo "No se detecta sesion grafica local. Abre la Ubuntu Desktop y ejecutalo alli." >&2
  exit 1
fi

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

log_dir="$repo_root/var/graphics_smoke"
mkdir -p "$log_dir"
timestamp="$(date '+%Y%m%d-%H%M%S')"

require_command() {
  local cmd="$1"
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Falta el comando requerido: $cmd" >&2
    exit 1
  fi
}

run_window_smoke() {
  local label="$1"
  shift
  local log_file="$log_dir/${timestamp}-${label}.log"
  local rc=0

  printf '\n[INFO] Lanzando %s durante %ss\n' "$label" "$timeout_seconds"
  set +e
  timeout --foreground -s INT "${timeout_seconds}" "$@" >"$log_file" 2>&1
  rc=$?
  set -e

  if grep -Eqi 'SIGABRT|Segmentation fault|core dumped|terminate called|Aborted' "$log_file"; then
    echo "[FAIL] $label ha generado un error fatal. Revisa $log_file" >&2
    exit 1
  fi

  case "$rc" in
    0|124|130|143)
      echo "[PASS] $label ha arrancado. Log: $log_file"
      ;;
    *)
      echo "[FAIL] $label ha devuelto codigo $rc. Revisa $log_file" >&2
      exit "$rc"
      ;;
  esac
}

require_command glxinfo
renderer="$(glxinfo -B 2>/dev/null | awk -F': ' '/OpenGL renderer string/{print $2; exit}')"
printf '[INFO] Renderer OpenGL: %s\n' "${renderer:-desconocido}"

if [[ "$run_rviz" == "true" ]]; then
  require_command rviz2
  run_window_smoke rviz2 rviz2
fi

if [[ "$run_gazebo" == "true" ]]; then
  if command -v gazebo >/dev/null 2>&1; then
    run_window_smoke gazebo gazebo --verbose
  elif command -v gz >/dev/null 2>&1; then
    run_window_smoke gz-sim gz sim
  else
    echo "Ni gazebo ni gz estan disponibles en PATH." >&2
    exit 1
  fi
fi

printf '\n[PASS] Smoke grafico local completado. Logs: %s\n' "$log_dir"
