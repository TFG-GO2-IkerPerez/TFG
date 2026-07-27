#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ -f "$repo_root/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$repo_root/.env"
  set +a
fi
# The prepared offline ASR contract is authoritative. Load it after user
# settings so a stale .env cannot re-enable downloads or replace the model.
# shellcheck disable=SC1091
source "$repo_root/scripts/source_prepared_asr_env.sh"
# shellcheck disable=SC1091
source "$repo_root/scripts/lib/nvidia_runtime_guard.sh"

# Import only the prepared NIC choice. Pulling the complete real-robot DDS
# profile into the parent process would leak CYCLONEDDS_URI into simulation.
go2_lab_env="${TFG_ROS_LAB_ENV:-$HOME/.config/tfg/ros_lab.env}"
if [[ -f "$go2_lab_env" ]]; then
  prepared_go2_interface="$(
    unset TFG_GO2_INTERFACE
    set +u
    # shellcheck disable=SC1090
    source "$go2_lab_env"
    printf '%s' "${TFG_GO2_INTERFACE:-}"
  )"
  if [[ -n "$prepared_go2_interface" && "$prepared_go2_interface" != *[[:space:]]* && "$prepared_go2_interface" != */* ]]; then
    export TFG_GO2_INTERFACE="$prepared_go2_interface"
  else
    echo "[WARN] Perfil Go2 sin una interfaz valida: $go2_lab_env" >&2
  fi
fi
# The validated promotion contract is authoritative for the local model. Load
# it after user settings so stale values in .env cannot bypass its evidence.
# shellcheck disable=SC1091
source "$repo_root/scripts/source_prepared_semantic_env.sh"

host="${TFG_CONTROL_CENTER_HOST:-127.0.0.1}"
port="${TFG_CONTROL_CENTER_PORT:-8010}"
open_browser="yes"
start_simulation="no"
dev_reload="no"
scenario="${TFG_SIM_SCENARIO:-lab_discovery}"
backend="${TFG_SIM_VOICE_BACKEND:-whisper}"
visualizers="yes"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/tfg_control_center.sh [opciones]

Opciones:
  --host HOST                 Host local. Default: 127.0.0.1.
  --port PORT                 Puerto local. Default: 8010.
  --no-browser                No abre navegador.
  --start-simulation          Lanza simulacion tras arrancar el Centro.
  --dev-reload                Recarga Uvicorn al editar codigo del Centro.
                              Solo desarrollo; incompatible con --start-simulation.
  --scenario lab_*            Escenario inicial si se usa --start-simulation.
  --backend mock|whisper|openai
  --headless                  No abre Gazebo/RViz desde el arranque inicial.
  -h, --help                  Muestra esta ayuda.

El Centro de Control es la entrada principal:
  - Simulacion: lanza Gazebo, RViz2, Nav2 y gateway de voz.
  - Robot real seguro: preflight, camaras, topics, rosbag y parada.
  - Panel tecnico: doctors, smokes, logs, procesos y evidencias.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host)
      host="${2:?Falta host}"
      shift 2
      ;;
    --port)
      port="${2:?Falta puerto}"
      shift 2
      ;;
    --no-browser)
      open_browser="no"
      shift
      ;;
    --start-simulation)
      start_simulation="yes"
      shift
      ;;
    --dev-reload)
      dev_reload="yes"
      shift
      ;;
    --scenario)
      scenario="${2:?Falta escenario}"
      shift 2
      ;;
    --backend)
      backend="${2:?Falta backend}"
      shift 2
      ;;
    --headless)
      visualizers="no"
      shift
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

case "$host" in
  127.0.0.1|localhost|::1)
    ;;
  *)
    echo "[FAIL] El Centro de Control solo puede enlazarse a loopback mientras no exista autenticacion: $host" >&2
    exit 2
    ;;
esac

case "$port" in
  ''|*[!0-9]*)
    echo "Puerto no valido: $port" >&2
    exit 2
    ;;
esac
if (( port < 1 || port > 65535 )); then
  echo "Puerto fuera de rango: $port" >&2
  exit 2
fi

if [[ "$dev_reload" == "yes" && "$start_simulation" == "yes" ]]; then
  echo "[FAIL] --dev-reload es solo para desarrollo web/API y no se combina con --start-simulation." >&2
  echo "Arranca el Centro sin runtime pesado o usa el modo normal para simulacion." >&2
  exit 2
fi

url_host="$host"
if [[ "$host" == *:* ]]; then
  url_host="[$host]"
fi
url="http://${url_host}:${port}/control"
api_base="http://${url_host}:${port}/api/control"
health_url="http://${url_host}:${port}/api/control/health"
log_dir="$repo_root/var/control_center/launcher"
mkdir -p "$log_dir"
log_file="$log_dir/control_center_latest.log"
pid_file="$repo_root/var/control_center/control_center.pid"
instance_lock_file="$log_dir/control_center.instance.lock"
instance_lock_fd=""

system_python="${PYTHON:-python3}"
venv_dir="$repo_root/.venv"
python_bin="$system_python"

python_has_deps() {
  "$1" - <<'PY'
import importlib.util
missing = [name for name in ("fastapi", "uvicorn", "pydantic") if importlib.util.find_spec(name) is None]
if missing:
    raise SystemExit(1)
PY
}

ensure_python_runtime() {
  if python_has_deps "$python_bin"; then
    return 0
  fi
  if [[ -x "$venv_dir/bin/python" ]] && python_has_deps "$venv_dir/bin/python"; then
    python_bin="$venv_dir/bin/python"
    echo "[TFG] Usando runtime Python existente: $python_bin"
    return 0
  fi
  echo "[WARN] FastAPI/Uvicorn no estan disponibles en el Python host."
  echo "[TFG] Preparando runtime local en $venv_dir"
  "$system_python" -m venv "$venv_dir" || {
    echo "[FAIL] No se pudo crear .venv. Instala python3-venv o ejecuta ./scripts/tfg_ubuntu_workstation.sh setup." >&2
    return 1
  }
  "$venv_dir/bin/python" -m pip install --upgrade pip >/dev/null
  "$venv_dir/bin/python" -m pip install \
    'fastapi>=0.110,<1.0' \
    'uvicorn>=0.29,<1.0' \
    'pydantic>=2.7,<3.0' \
    'httpx>=0.27,<1.0' \
    >/dev/null
  python_bin="$venv_dir/bin/python"
  python_has_deps "$python_bin"
}

wait_http_ready() {
  local deadline=$((SECONDS + 45))
  while (( SECONDS < deadline )); do
    if command -v curl >/dev/null 2>&1 && curl -fsS "$health_url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  return 1
}

has_local_display() {
  [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]
}

state_field() {
  local expression="$1"
  curl -fsS "$api_base/state" 2>/dev/null | python3 -c "import json,sys; d=json.load(sys.stdin); print($expression)" 2>/dev/null || true
}

listener_pids_for_port() {
  if ! command -v ss >/dev/null 2>&1; then
    return 0
  fi
  ss -ltnp 2>/dev/null | python3 -c '
import re
import sys

port = sys.argv[1]
for line in sys.stdin:
    parts = line.split()
    if len(parts) < 4:
        continue
    local_address = parts[3]
    if not local_address.endswith(":" + port):
        continue
    for match in re.finditer(r"pid=(\d+)", line):
        print(match.group(1))
' "$port"
}

process_cmdline() {
  local pid="$1"
  tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null || true
}

is_owned_control_center_pid() {
  local pid="$1"
  local owner=""
  local cmdline=""
  [[ "$pid" =~ ^[1-9][0-9]*$ ]] || return 1
  [[ -r "/proc/$pid/cmdline" ]] || return 1
  owner="$(stat -c '%u' "/proc/$pid" 2>/dev/null || true)"
  [[ "$owner" == "$(id -u)" ]] || return 1
  cmdline="$(process_cmdline "$pid")"
  [[ "$cmdline" == *"control_center.app:create_app"* ]] || return 1
  [[ "$cmdline" != *"tfg_control_center.sh"* ]]
}

stop_existing_control_center() {
  local -a pids=()
  mapfile -t pids < <(listener_pids_for_port | sort -un)
  if ((${#pids[@]} == 0)); then
    return 0
  fi
  local pid
  for pid in "${pids[@]}"; do
    if ! is_owned_control_center_pid "$pid"; then
      echo "[FAIL] El puerto ${port} esta ocupado por un proceso no gestionado (PID $pid); no se mata." >&2
      return 1
    fi
  done
  echo "[TFG] Cerrando Centro anterior en puerto ${port}: ${pids[*]}"
  for pid in "${pids[@]}"; do
    kill "$pid" >/dev/null 2>&1 || true
  done
  local deadline=$((SECONDS + 12))
  while (( SECONDS < deadline )); do
    if ! listener_pids_for_port | grep -q .; then
      return 0
    fi
    sleep 1
  done
  for pid in "${pids[@]}"; do
    if kill -0 "$pid" >/dev/null 2>&1 && is_owned_control_center_pid "$pid"; then
      kill -KILL "$pid" >/dev/null 2>&1 || true
    fi
  done
  if listener_pids_for_port | grep -q .; then
    echo "[FAIL] No se pudo liberar el puerto ${port} sin tocar procesos ajenos." >&2
    return 1
  fi
}

maybe_rebind_display_instance() {
  if ! has_local_display; then
    return 1
  fi
  local remote_display mode operation
  remote_display="$(state_field 'str(d.get("display", {}).get("available", False)).lower()')"
  mode="$(state_field 'd.get("mode", "IDLE")')"
  operation="$(state_field 'd.get("operation", "idle")')"
  if [[ "$remote_display" == "false" && "$mode" == "IDLE" && "$operation" == "idle" ]]; then
    echo "[WARN] Centro activo sin DISPLAY. Reiniciando para heredar la sesion grafica actual."
    stop_existing_control_center
    return 0
  fi
  if [[ "$remote_display" == "false" ]]; then
    echo "[WARN] Centro activo sin DISPLAY, pero no esta idle (${mode}/${operation}); no se reinicia automaticamente."
  fi
  return 1
}

acquire_instance_lock() {
  if ! command -v flock >/dev/null 2>&1; then
    echo "[FAIL] Falta flock; no se puede garantizar una unica instancia del Centro de Control." >&2
    return 1
  fi
  exec {instance_lock_fd}>"$instance_lock_file"
  if flock -n "$instance_lock_fd"; then
    return 0
  fi

  echo "[INFO] Otro lanzador del Centro de Control esta arrancando. Esperando su health local..."
  local deadline=$((SECONDS + 20))
  while (( SECONDS < deadline )); do
    if command -v curl >/dev/null 2>&1 && curl -fsS "$health_url" >/dev/null 2>&1; then
      echo "[PASS] Centro de Control listo desde el otro lanzador: $url"
      open_url
      exit 0
    fi
    sleep 1
  done
  echo "[FAIL] Otro lanzador mantiene la instancia sin publicar health en $health_url." >&2
  echo "Revisa $log_file antes de volver a intentarlo." >&2
  return 1
}

open_url() {
  if [[ "$open_browser" != "yes" ]]; then
    return 0
  fi
  if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
    echo "[WARN] Sin DISPLAY/WAYLAND_DISPLAY. Abre manualmente: $url"
    return 0
  fi
  if command -v xdg-open >/dev/null 2>&1; then
    if ! xdg-open "$url" >/dev/null 2>&1; then
      echo "[WARN] xdg-open no pudo abrir el navegador. Abre manualmente: $url" >&2
    fi
  else
    echo "[WARN] xdg-open no disponible. Abre manualmente: $url"
  fi
}

preflight_host() {
  echo
  echo "[TFG] Preflight host nativo"
  if [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then
    echo "[PASS] Sesion grafica detectada: DISPLAY=${DISPLAY:-<unset>} WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-<unset>}"
  else
    echo "[WARN] Sin DISPLAY/WAYLAND_DISPLAY: la web arrancara, pero no se abriran ventanas nativas por SSH."
  fi

  if command -v ss >/dev/null 2>&1 && ss -ltn 2>/dev/null | grep -q ":${port} "; then
    echo "[WARN] Puerto ${port} ocupado. Si no responde health, libera el proceso antes de arrancar."
  else
    echo "[PASS] Puerto ${port} libre o no listado como ocupado."
  fi

  if command -v docker >/dev/null 2>&1; then
    if docker info >/dev/null 2>&1; then
      echo "[PASS] Docker responde."
    else
      echo "[WARN] Docker instalado pero daemon no responde."
    fi
  else
    echo "[WARN] Docker no encontrado."
  fi

  if bash -lc "cd '$repo_root'; source scripts/source_ros_env.sh >/dev/null 2>&1 && command -v ros2 >/dev/null 2>&1"; then
    echo "[PASS] ROS2 disponible tras source_ros_env.sh."
  else
    echo "[WARN] ROS2 no disponible en el entorno actual."
  fi

  if [[ "${RMW_IMPLEMENTATION:-}" == "rmw_cyclonedds_cpp" ]]; then
    echo "[PASS] RMW_IMPLEMENTATION=rmw_cyclonedds_cpp."
  else
    echo "[WARN] RMW_IMPLEMENTATION actual: ${RMW_IMPLEMENTATION:-<unset>}. El Centro aplicara los scripts de entorno al lanzar flujos."
  fi

  if [[ -n "${CYCLONEDDS_URI:-}" ]]; then
    echo "[PASS] CYCLONEDDS_URI configurado (valor omitido por seguridad)."
  else
    echo "[INFO] CYCLONEDDS_URI no fijado globalmente; los scripts de Go2/simulacion configuran su perfil cuando procede."
  fi

  nvidia_runtime_detail=""
  if nvidia_runtime_detail="$(tfg_nvidia_runtime_mismatch_detail)"; then
    echo "[FAIL] Runtime NVIDIA incoherente: $nvidia_runtime_detail."
    echo "[FAIL] Reinicia Ubuntu antes de iniciar Gazebo o RViz."
  elif command -v glxinfo >/dev/null 2>&1; then
    renderer="$(timeout 4 glxinfo -B 2>/dev/null | awk -F': ' '/OpenGL renderer string/ {print $2; exit}' || true)"
    if [[ -n "$renderer" ]]; then
      echo "[PASS] Renderer OpenGL: $renderer"
    else
      echo "[WARN] glxinfo existe pero no devolvio renderer; puede ser normal por SSH."
    fi
  elif command -v nvidia-smi >/dev/null 2>&1; then
    echo "[PASS] NVIDIA visible: $(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -n1)"
  else
    echo "[INFO] Sin glxinfo/nvidia-smi en este contexto; revisa desde Panel tecnico si hace falta."
  fi

  if command -v pactl >/dev/null 2>&1 && pactl info >/dev/null 2>&1; then
    echo "[PASS] Audio Pulse/PipeWire disponible."
  elif command -v wpctl >/dev/null 2>&1 && wpctl status >/dev/null 2>&1; then
    echo "[PASS] Audio WirePlumber disponible."
  else
    echo "[WARN] Audio no verificado en este contexto; el microfono se valida desde la web."
  fi
  echo
}

if command -v curl >/dev/null 2>&1 && curl -fsS "$health_url" >/dev/null 2>&1; then
  if maybe_rebind_display_instance; then
    echo "[TFG] Se arrancara una nueva instancia con DISPLAY=${DISPLAY:-<unset>} WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-<unset>}."
  elif curl -fsS "$health_url" >/dev/null 2>&1; then
    echo "[PASS] Centro de Control ya activo: $url"
    open_url
    exit 0
  fi
elif listener_pids_for_port | grep -q .; then
  stop_existing_control_center || {
    echo "[FAIL] No se puede arrancar el Centro de Control mientras el puerto ${port} no sea gestionable." >&2
    exit 1
  }
fi

acquire_instance_lock || exit 1

# A launcher may have won the lock while this process was checking a stale port.
if command -v curl >/dev/null 2>&1 && curl -fsS "$health_url" >/dev/null 2>&1; then
  echo "[PASS] Centro de Control ya activo: $url"
  open_url
  exit 0
fi

preflight_host

ensure_python_runtime || {
  echo "[FAIL] No se puede arrancar el Centro de Control en host nativo." >&2
  echo "Ejecuta primero: ./scripts/tfg_ubuntu_workstation.sh setup" >&2
  exit 1
}

if [[ "${TFG_SEMANTIC_LOCAL_AUTOSTART:-0}" =~ ^(1|true|yes)$ ]]; then
  if ! "$repo_root/scripts/start_local_semantic_model.sh" --quiet; then
    echo "[WARN] Modelo semantico local no disponible; rules y Gemini opcional siguen activos." >&2
  fi
fi

export TFG_REPO_ROOT="$repo_root"
export PYTHONPATH="$repo_root/ros2_ws/src/apps/control_center${PYTHONPATH:+:$PYTHONPATH}"

echo "[TFG] Arrancando Centro de Control"
echo "[TFG] URL:  $url"
echo "[TFG] Logs: $log_file"
echo "[TFG] No se lanza simulacion automaticamente salvo --start-simulation."
if [[ "$dev_reload" == "yes" ]]; then
  echo "[TFG] Modo dev reload activo: Uvicorn reiniciara la API al editar el Centro."
  echo "[TFG] No usar este modo con robot real ni simulacion en curso."
fi

: >"$log_file"
uvicorn_args=(
  -m uvicorn
  control_center.app:create_app
  --factory
  --host "$host"
  --port "$port"
)
if [[ "$dev_reload" == "yes" ]]; then
  uvicorn_args+=(
    --reload
    --reload-dir "$repo_root/ros2_ws/src/apps/control_center"
  )
fi
server_grouped="no"
if command -v setsid >/dev/null 2>&1; then
  setsid "$python_bin" "${uvicorn_args[@]}" >>"$log_file" 2>&1 &
  server_grouped="yes"
else
  "$python_bin" "${uvicorn_args[@]}" >>"$log_file" 2>&1 &
fi
server_pid="$!"
printf '%s\n' "$server_pid" >"$pid_file"

cleanup() {
  server_is_alive() {
    if [[ "$server_grouped" == "yes" ]]; then
      kill -0 -- "-$server_pid" >/dev/null 2>&1
    else
      kill -0 "$server_pid" >/dev/null 2>&1
    fi
  }

  if server_is_alive; then
    echo
    echo "[TFG] Cerrando Centro de Control ($server_pid)"
    if [[ "$server_grouped" == "yes" ]]; then
      kill -TERM -- "-$server_pid" >/dev/null 2>&1 || true
    fi
    kill -TERM "$server_pid" >/dev/null 2>&1 || true
    local deadline=$((SECONDS + 10))
    while server_is_alive && (( SECONDS < deadline )); do
      sleep 0.2
    done
    if server_is_alive; then
      if [[ "$server_grouped" == "yes" ]]; then
        kill -KILL -- "-$server_pid" >/dev/null 2>&1 || true
      fi
      kill -KILL "$server_pid" >/dev/null 2>&1 || true
    fi
    wait "$server_pid" >/dev/null 2>&1 || true
  fi
  if [[ -f "$pid_file" ]] && [[ "$(cat "$pid_file" 2>/dev/null || true)" == "$server_pid" ]]; then
    rm -f "$pid_file"
  fi
}

handle_termination() {
  local signal_name="$1"
  local exit_code="$2"
  trap - EXIT HUP INT TERM
  echo "[TFG] Recibida senal $signal_name; cerrando el Centro de Control."
  cleanup
  exit "$exit_code"
}

trap cleanup EXIT
trap 'handle_termination HUP 129' HUP
trap 'handle_termination INT 130' INT
trap 'handle_termination TERM 143' TERM

if ! wait_http_ready; then
  echo "[FAIL] Centro de Control no respondio en $health_url" >&2
  echo "Ultimas lineas:"
  tail -n 80 "$log_file" || true
  exit 1
fi

echo "[PASS] Centro de Control listo: $url"
open_url

if [[ "$start_simulation" == "yes" ]]; then
  if ! command -v curl >/dev/null 2>&1; then
    echo "[WARN] curl no disponible; no se puede solicitar --start-simulation."
  else
    payload="{\"scenario\":\"$scenario\",\"backend\":\"$backend\",\"visualizers\":$([[ "$visualizers" == "yes" ]] && echo true || echo false),\"force_stop_existing\":true}"
    echo "[TFG] Solicitando simulacion inicial: $scenario / $backend"
    curl -fsS -X POST "$api_base/start-simulation" \
      -H 'Content-Type: application/json' \
      -d "$payload" >/dev/null || echo "[WARN] No se pudo solicitar simulacion inicial."
  fi
fi

echo "[TFG] Manteniendo proceso del Centro activo. Pulsa Ctrl+C para cerrar solo la API de control."
wait "$server_pid"
