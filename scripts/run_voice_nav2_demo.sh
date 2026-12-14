#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$repo_root/scripts/lib/docker_source_fingerprint.sh"
# shellcheck disable=SC1091
source "$repo_root/scripts/lib/nvidia_runtime_guard.sh"

backend="whisper"
model="${TURTLEBOT3_MODEL:-waffle}"
robot_profile="${TFG_SIM_ROBOT_PROFILE:-go2_visual}"
open_browser="yes"
gui="yes"
rebuild_gateway="no"
force_clean="no"
stop_compose_project="no"
scenario="${TFG_SIM_SCENARIO:-lab_semantic}"
port="8000"
control_center_url="${TFG_CONTROL_CENTER_URL:-http://127.0.0.1:8010/control}"
gateway_build_heartbeat="${TFG_GATEWAY_BUILD_HEARTBEAT_SECONDS:-15}"
gateway_build_timeout="${TFG_GATEWAY_BUILD_TIMEOUT_SECONDS:-1200}"
robot_x="${TFG_SIM_ROBOT_X:-0.0}"
robot_y="${TFG_SIM_ROBOT_Y:-0.0}"
robot_yaw="${TFG_SIM_ROBOT_YAW:-0.0}"
rviz_config="$repo_root/config/rviz/voice_nav2_sim_demo.rviz"
rviz_software_config="$repo_root/config/rviz/voice_nav2_sim_demo_software.rviz"
nav_params="$repo_root/config/nav2/nav2_params_tfg.yaml"
gazebo_world="$repo_root/config/gazebo/tfg_semantic_lab.world"
release_owned_processes_file="${TFG_SIM_RELEASE_OWNED_PROCESSES_FILE:-}"
release_owned_containers_file="${TFG_SIM_RELEASE_OWNED_CONTAINERS_FILE:-}"
yolo_observer_mode="${TFG_SIM_YOLO_OBSERVER:-auto}"
yolo_observer_config="${TFG_SIM_YOLO_CONFIG:-$repo_root/config/perception/yolo26_sim_observer.yaml}"
yolo_observer_contract="${TFG_SIM_YOLO_CONTRACT:-$repo_root/config/perception/yolo26_sim_observer_contract.json}"
yolo_observer_venv="${TFG_YOLO26_VENV:-$repo_root/.deps/perception-venv}"
yolo_observer_prompted_weights="$repo_root/.deps/perception/yoloe-26s-seg-lab-prompts.pt"
yolo_observer_baseline_weights="$repo_root/.deps/perception/yolo26n.pt"
if [[ -n "${TFG_YOLO26_WEIGHTS:-}" ]]; then
  yolo_observer_weights="$TFG_YOLO26_WEIGHTS"
elif [[ -s "$yolo_observer_prompted_weights" ]]; then
  yolo_observer_weights="$yolo_observer_prompted_weights"
else
  yolo_observer_weights="$yolo_observer_baseline_weights"
fi
if [[ -n "${TFG_SIM_YOLO_MODEL:-}" ]]; then
  yolo_observer_model="$TFG_SIM_YOLO_MODEL"
elif [[ "$yolo_observer_weights" == "$yolo_observer_prompted_weights" ]]; then
  yolo_observer_model="yoloe26s_lab"
else
  yolo_observer_model="yolo26n"
fi
yolo_observer_device="${TFG_SIM_YOLO_DEVICE:-auto}"
yolo_observer_image_topic="/tfg/sim/orbital/image_raw"
yolo_observer_camera_info_topic="/tfg/sim/orbital/camera_info"
yolo_observer_inventory_topic="/tfg/perception/yolo_inference/detections"
yolo_observer_health_topic="/tfg/perception/yolo_inference/health"
yolo_observer_annotated_topic="/tfg/perception/yolo_inference/annotated"
yolo_observer_enabled="no"
yolo_observer_site_dir=""
yolo_observer_pid=""
yolo_observer_status="disabled"
yolo_observer_reason=""
last_started_pid=""

require_usable_x11_display() {
  if [[ -z "${DISPLAY:-}" ]]; then
    echo "No hay DISPLAY X11. WAYLAND_DISPLAY por si solo no es suficiente para esta demo." >&2
    echo "Lanza este script desde una sesion Ubuntu con XWayland/X11, o usa --headless." >&2
    return 1
  fi
  if ! command -v xwininfo >/dev/null 2>&1; then
    echo "Falta xwininfo para validar el DISPLAY X11 requerido por los smokes graficos." >&2
    return 1
  fi
  if ! timeout --foreground --kill-after=1s 5s xwininfo -root -tree >/dev/null 2>&1; then
    echo "DISPLAY no apunta a un servidor X11 utilizable: $DISPLAY" >&2
    return 1
  fi
}

force_simulation_safety_env() {
  export TFG_TARGET_MODE="SIMULATION"
  export TFG_GO2_REAL_MOTION_ENABLE="0"
  export TFG_GO2_REAL_NAV_ENABLE="0"
  export TFG_GO2_REAL_ARM_ENABLE="0"
  export TFG_GO2_REAL_FULL_ENABLE="0"
  export TFG_GO2_ALLOW_SUPERVISED_PUBLISH="0"
  export TFG_GO2_BRIDGE_ARMED="0"
  export TFG_GO2_BRIDGE_BACKEND="dry_run"
  export TFG_GO2_COMMAND_TRANSPORT="audit_log"
  export TFG_GO2_ROBOT_IP=""
}

usage() {
  cat <<'EOF'
Uso:
  ./scripts/run_voice_nav2_demo.sh [--backend mock|whisper|openai] [--robot-profile go2_visual|turtlebot_legacy] [--model waffle|burger|waffle_pi] [--scenario lab_basic|lab_semantic|lab_obstacles|lab_interaction|lab_discovery|lab_office|lab_stress] [--yolo-observer|--no-yolo-observer] [--headless] [--no-browser] [--rebuild-gateway] [--force-clean] [--stop-compose-project]

Arranca una demo real de simulacion:
  - Gazebo + Go2 visual + Nav2 + RViz2 en Ubuntu local
  - locomocion diferencial validada y oculta bajo la apariencia Go2
  - camara orbital, objetos interactivos y brazo simulado Z1/D1 visible
  - YOLO26 local sobre frames orbitales reales, aislado como observador 2D
  - Voice Gateway tecnico en http://127.0.0.1:8000/demo
  - Centro de Control canonico en http://127.0.0.1:8010/control

La web autoejecuta las acciones seguras en simulacion; Gazebo/RViz muestran su evidencia.
YOLO usa modo auto por defecto: si el runtime preparado no esta disponible, el
catalogo geometrico sigue activo y el fallo queda visible. --yolo-observer
convierte esa ausencia en fallo de arranque; --no-yolo-observer lo desactiva.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --backend)
      backend="${2:?Falta backend}"
      shift 2
      ;;
    --model)
      model="${2:?Falta modelo}"
      shift 2
      ;;
    --robot-profile)
      robot_profile="${2:?Falta perfil de robot}"
      shift 2
      ;;
    --scenario)
      scenario="${2:?Falta escenario}"
      shift 2
      ;;
    --yolo-observer)
      yolo_observer_mode="required"
      shift
      ;;
    --no-yolo-observer)
      yolo_observer_mode="off"
      shift
      ;;
    --headless)
      gui="no"
      shift
      ;;
    --no-browser)
      open_browser="no"
      shift
      ;;
    --rebuild-gateway)
      rebuild_gateway="yes"
      shift
      ;;
    --force-clean)
      force_clean="yes"
      shift
      ;;
    --stop-compose-project)
      stop_compose_project="yes"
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

case "${yolo_observer_mode,,}" in
  auto|1|true|yes)
    yolo_observer_mode="auto"
    ;;
  required|strict)
    yolo_observer_mode="required"
    ;;
  off|0|false|no)
    yolo_observer_mode="off"
    ;;
  *)
    echo "TFG_SIM_YOLO_OBSERVER debe ser auto, required u off." >&2
    exit 2
    ;;
esac
if [[ ! "$yolo_observer_device" =~ ^(auto|cpu|cuda|cuda:[0-9]+|[0-9]+)$ ]]; then
  echo "TFG_SIM_YOLO_DEVICE no valido: $yolo_observer_device" >&2
  exit 2
fi

if [[ -f "$repo_root/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$repo_root/.env"
  set +a
fi
# Keep the prepared local ASR artifact authoritative over stale user values.
# shellcheck disable=SC1091
source "$repo_root/scripts/source_prepared_asr_env.sh"
# This entrypoint is simulation-only. Neutralize stale hardware flags after
# loading user configuration so it can never select UnitreeRealRuntime.
if [[ "${TFG_TARGET_MODE:-SIMULATION}" == HARDWARE* ]]; then
  echo "[WARN] TFG_TARGET_MODE hardware ignorado por el launcher de simulacion." >&2
fi
# The promoted model contract overrides stale local values and activates the
# validated recovery chain. Cloud credentials remain private in .env.
# shellcheck disable=SC1091
source "$repo_root/scripts/source_prepared_semantic_env.sh"
force_simulation_safety_env

case "$backend" in
  mock)
    export VOICE_GATEWAY_TRANSCRIBER="mock"
    echo "[WARN] Backend mock: no transcribe el audio del microfono."
    echo "[WARN] Sirve para comandos escritos y smokes; para hablar usa --backend whisper."
    ;;
  whisper)
    export VOICE_GATEWAY_TRANSCRIBER="faster_whisper"
    ;;
  openai)
    export VOICE_GATEWAY_TRANSCRIBER="openai"
    if [[ -z "${OPENAI_API_KEY:-}" ]]; then
      echo "OPENAI_API_KEY no esta configurado. Edita .env o usa --backend whisper." >&2
      exit 2
    fi
    ;;
  *)
    echo "Backend no soportado: $backend" >&2
    exit 2
    ;;
esac

case "$scenario" in
  lab_basic|lab_semantic|lab_obstacles|lab_interaction|lab_discovery|lab_office|lab_stress)
    ;;
  *)
    echo "Escenario no soportado: $scenario" >&2
    echo "Disponibles: lab_basic, lab_semantic, lab_obstacles, lab_interaction, lab_discovery, lab_office, lab_stress" >&2
    exit 2
    ;;
esac
export TFG_SIM_SCENARIO="$scenario"

# Gazebo Classic creates a GLX context even when its server-side rendering is
# configured as software. After a driver update, fail before touching the
# active simulation slot if userspace and the loaded NVIDIA module disagree.
tfg_require_consistent_nvidia_runtime || exit 1

if [[ "$scenario" == "lab_discovery" ]]; then
  # La vista orbital fija aporta el inventario inicial. El giro de la base solo
  # queda como recuperacion explicita cuando falte evidencia espacial util.
  robot_x="${TFG_DISCOVERY_ROBOT_X:-0.0}"
  robot_y="${TFG_DISCOVERY_ROBOT_Y:-0.0}"
  robot_yaw="${TFG_DISCOVERY_ROBOT_YAW:-0.0}"
fi

# Reserve the simulation slot before creating a new run directory or replacing
# the `latest` symlink. The stopper must still see the previous session's PID
# registry when --force-clean is requested.
if pgrep -x gzserver >/dev/null 2>&1; then
  if [[ "$force_clean" != "yes" || -n "$release_owned_processes_file" ]]; then
    echo "[FAIL] Ya hay un gzserver vivo: parece que otra simulacion esta en marcha." >&2
    echo "       Para la anterior con ./scripts/stop_voice_nav2_demo.sh," >&2
    echo "       o relanza fuera del release con --force-clean para reaprovechar el host." >&2
    exit 3
  fi
fi
if [[ "$force_clean" == "yes" && -z "$release_owned_processes_file" ]]; then
  "$repo_root/scripts/stop_voice_nav2_demo.sh" >/dev/null 2>&1 || true
fi

scenario_dir="$repo_root/var/generated_scenarios/$scenario"
semantic_props="$scenario_dir/tfg_demo_stations.sdf"
semantic_objects_dir="$scenario_dir/objects"
scenario_map_dir="$scenario_dir/maps"
nav_map="${TFG_NAV_MAP:-$scenario_map_dir/tfg_semantic_demo.yaml}"

if [[ "$gui" == "yes" ]]; then
  require_usable_x11_display || exit 1
fi

set +u
export TFG_SOURCE_WORKSPACE_OVERLAY=0
# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"
unset TFG_SOURCE_WORKSPACE_OVERLAY
set -u

# El dominio y loopback separan la simulacion del robot real. Este entrypoint es
# simulation-only: no admite ampliar DDS a la red ni inyectar una URI externa.
if [[ "${TFG_SIM_ROS_LOCALHOST_ONLY:-1}" != "1" ]]; then
  echo "[FAIL] La simulacion exige TFG_SIM_ROS_LOCALHOST_ONLY=1." >&2
  exit 2
fi
if [[ -n "${TFG_SIM_CYCLONEDDS_URI:-}" || -n "${TFG_SIM_VOICE_GATEWAY_CYCLONEDDS_URI:-}" ]]; then
  echo "[FAIL] La simulacion no acepta configuraciones DDS externas." >&2
  exit 2
fi
export ROS_LOCALHOST_ONLY="1"
export ROS_DOMAIN_ID="${TFG_SIM_ROS_DOMAIN_ID:-42}"
export GAZEBO_MODEL_DATABASE_URI=""
gazebo_local_models="$repo_root/ros2_ws/src/bringup/robot_bringup/models:/usr/share/gazebo-11/models"
if [[ "$robot_profile" == "turtlebot_legacy" ]]; then
  export TURTLEBOT3_MODEL="$model"
  gazebo_local_models+=":/opt/ros/humble/share/turtlebot3_gazebo/models"
else
  unset TURTLEBOT3_MODEL
fi
export GAZEBO_MODEL_PATH="$gazebo_local_models"
export TFG_REPO_ROOT="$repo_root"
export TFG_RELEASE_IMAGE="tfg/robot-release:local"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR=1
export VOICE_GATEWAY_ROS_SERVICE_NAME="/hri/submit_high_level_command"
# Simulacion permisiva por defecto: en sim el robot actua sin confirmaciones ni
# geofence estricto (seguro pero NO bloqueante). Desactivable con TFG_SIM_PERMISSIVE=0.
# No afecta a hardware: HARDWARE_* ignora este flag (sus puertas siguen intactas).
export TFG_SIM_PERMISSIVE="${TFG_SIM_PERMISSIVE:-1}"
export VOICE_GATEWAY_SIMULATION_AUTO_EXECUTE_DIALOGUE="${VOICE_GATEWAY_SIMULATION_AUTO_EXECUTE_DIALOGUE:-1}"
export VOICE_GATEWAY_SIMULATION_ADVISORY_SCAN_GATE="${VOICE_GATEWAY_SIMULATION_ADVISORY_SCAN_GATE:-1}"
if [[ -z "${VOICE_GATEWAY_TTS_BACKEND:-}" ]]; then
  if [[ -s "$repo_root/.deps/piper/voices/es_ES-davefx-medium.onnx" ]]; then
    export VOICE_GATEWAY_TTS_BACKEND="piper"
  else
    export VOICE_GATEWAY_TTS_BACKEND="piper"
  fi
fi

arm_visual_entity=""
arm_visual_sdf=""
case "$robot_profile" in
  go2_visual)
    robot_name="tfg_go2"
    robot_display_name="Go2 visual con brazo Z1/D1 simulado"
    robot_sdf="$repo_root/ros2_ws/src/bringup/robot_bringup/models/tfg_go2/model.sdf"
    arm_visual_entity="tfg_go2_d1_visual"
    arm_visual_sdf="$repo_root/ros2_ws/src/bringup/robot_bringup/models/tfg_go2_d1_visual/model.sdf"
    state_publisher_launch="go2_visual_state_publisher.launch.py"
    ;;
  turtlebot_legacy)
    robot_name="turtlebot3_${TURTLEBOT3_MODEL}"
    robot_display_name="TurtleBot3 ${TURTLEBOT3_MODEL} (legado)"
    robot_sdf="$repo_root/config/gazebo/waffle_tfg.model"
    state_publisher_launch="turtlebot3_state_publisher_plain.launch.py"
    if [[ "$TURTLEBOT3_MODEL" != "waffle" ]]; then
      candidate_sdf="/opt/ros/humble/share/turtlebot3_gazebo/models/turtlebot3_${TURTLEBOT3_MODEL}/model.sdf"
      if [[ -f "$candidate_sdf" ]]; then
        robot_sdf="$candidate_sdf"
      fi
    fi
    ;;
  *)
    echo "Perfil de robot no soportado: $robot_profile" >&2
    echo "Disponibles: go2_visual, turtlebot_legacy" >&2
    exit 2
    ;;
esac
export TFG_SIM_ROBOT_PROFILE="$robot_profile"
export TFG_SIM_GAZEBO_MODEL_NAME="$robot_name"

echo "[TFG] Generando escenario determinista: $scenario"
python3 "$repo_root/tools/sim_world_generator.py" \
  --scenario "$scenario" \
  --sdf "$semantic_props" \
  --objects-dir "$semantic_objects_dir" \
  --map-dir "$scenario_map_dir"

for required_asset in "$rviz_config" "$semantic_props" "$nav_map" "$nav_params" "$gazebo_world" "$robot_sdf"; do
  if [[ ! -f "$required_asset" ]]; then
    echo "Falta asset requerido de simulacion: $required_asset" >&2
    exit 1
  fi
done
if [[ ! -d "$semantic_objects_dir" ]]; then
  echo "Falta directorio de objetos SDF requeridos: $semantic_objects_dir" >&2
  exit 1
fi
mapfile -t semantic_object_sdfs < <(
  find "$semantic_objects_dir" -maxdepth 1 -type f -name 'tfg_object_*.sdf' -printf '%f\n' \
    | LC_ALL=C sort
)
if (( ${#semantic_object_sdfs[@]} == 0 )); then
  echo "[FAIL] El escenario $scenario no genero objetos interactuables independientes." >&2
  exit 1
fi

if [[ "$gui" == "yes" && "${TFG_RVIZ_FORCE_FULL:-0}" != "1" && -f "$rviz_software_config" ]]; then
  if command -v glxinfo >/dev/null 2>&1 && glxinfo -B 2>/dev/null | grep -qiE "llvmpipe|software rasterizer"; then
    rviz_config="$rviz_software_config"
    echo "[WARN] Renderer software detectado; RViz usara perfil sin mapas raster para evitar el fallo GLSL."
  fi
fi

timestamp="$(date '+%Y%m%d-%H%M%S')"
log_dir="$repo_root/var/voice_nav2_demo/$timestamp"
latest_dir="$repo_root/var/voice_nav2_demo/latest"
model_cache_dir="$repo_root/var/cache/huggingface"
snapshot_dir="$repo_root/var/sim_snapshots"
mkdir -p \
  "$log_dir" \
  "$repo_root/var/voice_nav2_demo" \
  "$repo_root/var/tts" \
  "$repo_root/.deps/asr" \
  "$repo_root/.deps/piper" \
  "$snapshot_dir" \
  "$model_cache_dir"
export TFG_SIM_SNAPSHOT_DIR="$snapshot_dir"
rm -rf "$latest_dir"
ln -s "$(basename "$log_dir")" "$latest_dir"
pid_file="$log_dir/pids.env"
touch "$pid_file"
demo_ready="no"
gateway_build_pid=""

cleanup_failed_start() {
  local rc=$?
  trap - EXIT
  if [[ -n "$gateway_build_pid" ]] && kill -0 "$gateway_build_pid" >/dev/null 2>&1; then
    kill -- "-$gateway_build_pid" >/dev/null 2>&1 || kill "$gateway_build_pid" >/dev/null 2>&1 || true
    wait "$gateway_build_pid" >/dev/null 2>&1 || true
  fi
  if [[ "$demo_ready" != "yes" && "$rc" -ne 0 ]]; then
    echo "[WARN] El arranque fallo; cerrando procesos parciales de la simulacion." >&2
    if [[ -n "$release_owned_processes_file" ]]; then
      echo "[WARN] La invocacion de release cerrara solo los procesos registrados." >&2
    else
      "$repo_root/scripts/stop_voice_nav2_demo.sh" >/dev/null 2>&1 || true
    fi
  fi
  exit "$rc"
}
trap cleanup_failed_start EXIT

case "$gateway_build_heartbeat" in
  ''|*[!0-9]*|0)
    echo "TFG_GATEWAY_BUILD_HEARTBEAT_SECONDS debe ser un entero positivo." >&2
    exit 2
    ;;
esac
case "$gateway_build_timeout" in
  ''|*[!0-9]*|0)
    echo "TFG_GATEWAY_BUILD_TIMEOUT_SECONDS debe ser un entero positivo." >&2
    exit 2
    ;;
esac

if [[ "${TFG_SIM_PLAIN_CYCLONE:-0}" != "1" ]]; then
  cyclonedds_file="$log_dir/cyclonedds-local.xml"
  cat >"$cyclonedds_file" <<'XML'
<CycloneDDS xmlns="https://cdds.io/config">
  <Domain id="any">
    <General>
      <AllowMulticast>false</AllowMulticast>
      <MaxMessageSize>65500B</MaxMessageSize>
    </General>
    <Discovery>
      <ParticipantIndex>auto</ParticipantIndex>
      <MaxAutoParticipantIndex>512</MaxAutoParticipantIndex>
      <Peers>
        <Peer Address="127.0.0.1"/>
      </Peers>
    </Discovery>
  </Domain>
</CycloneDDS>
XML
  export CYCLONEDDS_URI="file://$cyclonedds_file"
else
  unset CYCLONEDDS_URI
fi
if [[ "${CYCLONEDDS_URI:-}" == "file://$repo_root/"* ]]; then
  cyclone_host_path="${CYCLONEDDS_URI#file://"$repo_root"}"
  export VOICE_GATEWAY_CYCLONEDDS_URI="file:///workspace$cyclone_host_path"
else
  export VOICE_GATEWAY_CYCLONEDDS_URI="${CYCLONEDDS_URI:-}"
fi

runtime_env="$log_dir/runtime.env"
{
  printf 'export TFG_SIM_ROS_LOCALHOST_ONLY=%q\n' "$ROS_LOCALHOST_ONLY"
  printf 'export TFG_SIM_ROS_DOMAIN_ID=%q\n' "$ROS_DOMAIN_ID"
  printf 'export TFG_SIM_CYCLONEDDS_URI=%q\n' "${CYCLONEDDS_URI:-}"
  printf 'export TFG_SIM_RUNTIME_LOG_DIR=%q\n' "$log_dir"
  printf 'export TFG_SIM_SNAPSHOT_DIR=%q\n' "$TFG_SIM_SNAPSHOT_DIR"
  printf 'export TFG_SIM_ROBOT_PROFILE=%q\n' "$TFG_SIM_ROBOT_PROFILE"
  printf 'export TFG_SIM_GAZEBO_MODEL_NAME=%q\n' "$TFG_SIM_GAZEBO_MODEL_NAME"
} >"$runtime_env"

record_pid() {
  local name="$1"
  local pid="$2"
  printf '%s=%s\n' "$name" "$pid" >>"$pid_file"
}

process_start_ticks() {
  local pid="$1"
  local stat_line stat_tail
  local -a stat_fields=()
  IFS= read -r stat_line <"/proc/$pid/stat" || return 1
  stat_tail="${stat_line##*) }"
  read -r -a stat_fields <<<"$stat_tail"
  [[ ${#stat_fields[@]} -ge 20 ]] || return 1
  printf '%s' "${stat_fields[19]}"
}

record_release_owned_pid() {
  local name="$1"
  local pid="$2"
  local metadata owner_uid process_group session_id start_ticks
  [[ -n "$release_owned_processes_file" ]] || return 0
  metadata="$(ps -o uid=,pgid=,sid= -p "$pid" 2>/dev/null | awk 'NF {print $1, $2, $3; exit}')"
  read -r owner_uid process_group session_id <<<"$metadata"
  start_ticks="$(process_start_ticks "$pid" 2>/dev/null || true)"
  [[ "$owner_uid" == "$(id -u)" && "$pid" =~ ^[0-9]+$ && \
    "$process_group" =~ ^[0-9]+$ && "$session_id" =~ ^[0-9]+$ && \
    "$start_ticks" =~ ^[0-9]+$ ]] || return 1
  name="${name//$'\t'/ }"
  printf '%s\t%s\t%s\t%s\t%s\n' \
    "$pid" "$process_group" "$session_id" "$start_ticks" "$name" \
    >>"$release_owned_processes_file"
}

record_release_owned_container() {
  local container_id="$1"
  [[ -n "$release_owned_containers_file" && -n "$container_id" ]] || return 0
  printf '%s\n' "$container_id" >>"$release_owned_containers_file"
}

start_background() {
  local name="$1"
  local log_file="$2"
  local pid
  shift 2
  nohup setsid "$@" >"$log_file" 2>&1 </dev/null &
  pid="$!"
  last_started_pid="$pid"
  record_pid "$name" "$pid"
  record_release_owned_pid "$name" "$pid" || true
}

configure_yolo_observer() {
  local missing=""
  if [[ "$yolo_observer_mode" == "off" ]]; then
    yolo_observer_status="disabled"
    yolo_observer_reason="disabled_by_operator"
    return 0
  fi
  for required_path in \
    "$yolo_observer_config" \
    "$yolo_observer_contract" \
    "$yolo_observer_weights" \
    "$yolo_observer_venv/bin/python"; do
    if [[ ! -s "$required_path" ]]; then
      missing="$required_path"
      break
    fi
  done
  if [[ -n "$missing" ]]; then
    yolo_observer_reason="prepared_runtime_missing:$missing"
  elif ! yolo_observer_site_dir="$(
    "$yolo_observer_venv/bin/python" - <<'PY'
import site
print(site.getsitepackages()[0])
PY
  )"; then
    yolo_observer_reason="prepared_runtime_site_packages_unavailable"
  elif ! env -u PYTHONPATH PYTHONNOUSERSITE=1 \
    "$yolo_observer_venv/bin/python" - <<'PY' >/dev/null 2>&1
import torch
import ultralytics

assert ultralytics.__version__
assert torch.__version__
PY
  then
    yolo_observer_reason="prepared_runtime_import_failed"
  else
    if [[ "$yolo_observer_device" == "auto" ]]; then
      if env -u PYTHONPATH PYTHONNOUSERSITE=1 \
        "$yolo_observer_venv/bin/python" - <<'PY' >/dev/null 2>&1
import torch
raise SystemExit(0 if torch.cuda.is_available() else 1)
PY
      then
        yolo_observer_device="0"
      else
        yolo_observer_device="cpu"
      fi
    fi
    if [[ "$yolo_observer_device" != "cpu" ]] && ! env -u PYTHONPATH \
      PYTHONNOUSERSITE=1 "$yolo_observer_venv/bin/python" - <<'PY' >/dev/null 2>&1
import torch
raise SystemExit(0 if torch.cuda.is_available() else 1)
PY
    then
      yolo_observer_reason="cuda_requested_but_unavailable"
    else
      yolo_observer_enabled="yes"
      yolo_observer_status="prepared"
      yolo_observer_reason=""
      return 0
    fi
  fi

  yolo_observer_enabled="no"
  yolo_observer_status="catalog_fallback"
  if [[ "$yolo_observer_mode" == "required" ]]; then
    echo "[FAIL] YOLO requerido, pero no esta preparado: $yolo_observer_reason" >&2
    return 1
  fi
  echo "[WARN] YOLO no esta preparado: $yolo_observer_reason" >&2
  echo "[WARN] Continua el catalogo geometrico etiquetado; no se aparenta inferencia." >&2
}

stop_yolo_observer_process() {
  local process_group=""
  [[ -n "$yolo_observer_pid" ]] || return 0
  if ! kill -0 "$yolo_observer_pid" >/dev/null 2>&1; then
    return 0
  fi
  process_group="$(ps -o pgid= -p "$yolo_observer_pid" 2>/dev/null | tr -d ' ' || true)"
  if [[ "$process_group" == "$yolo_observer_pid" ]]; then
    kill -TERM -- "-$process_group" >/dev/null 2>&1 || true
  else
    kill -TERM "$yolo_observer_pid" >/dev/null 2>&1 || true
  fi
  local deadline=$((SECONDS + 5))
  while kill -0 "$yolo_observer_pid" >/dev/null 2>&1 && ((SECONDS < deadline)); do
    sleep 0.1
  done
  if kill -0 "$yolo_observer_pid" >/dev/null 2>&1; then
    if [[ "$process_group" == "$yolo_observer_pid" ]]; then
      kill -KILL -- "-$process_group" >/dev/null 2>&1 || true
    else
      kill -KILL "$yolo_observer_pid" >/dev/null 2>&1 || true
    fi
  fi
}

capture_string_topic() {
  local topic="$1"
  local output="$2"
  local timeout_seconds="${3:-12}"
  timeout --foreground --kill-after=1s "$timeout_seconds" \
    ros2 topic echo --once --full-length --field data \
      "$topic" std_msgs/msg/String >"$output" 2>"${output}.stderr"
}

observer_evidence_python() {
  if [[ -x "$repo_root/.venv/bin/python" ]]; then
    printf '%s\n' "$repo_root/.venv/bin/python"
    return 0
  fi
  command -v python3
}

write_yolo_fallback_evidence() {
  local reason="$1"
  local python_bin
  python_bin="$(observer_evidence_python)"
  "$python_bin" - \
    "$log_dir/yolo_inference_readiness.json" "$scenario" "$reason" <<'PY'
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

output = Path(sys.argv[1])
scenario = sys.argv[2]
reason = sys.argv[3]
payload = {
    "schema": "tfg.simulation.yolo-observer-readiness.v1",
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "ok": False,
    "identity": "yolo_inference",
    "scenario": scenario,
    "observer_ready": False,
    "reason": reason,
    "authority": {
        "geometry": "simulated_orbital_camera_ground_truth",
        "object_ids": "simulated_orbital_camera_ground_truth",
        "movement_authorization": "none",
    },
    "fallback": {
        "active": True,
        "label": "catalog_geometry_fallback",
        "source": "simulated_orbital_camera_ground_truth",
    },
}
output.parent.mkdir(parents=True, exist_ok=True)
temporary = output.with_suffix(".json.tmp")
temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
os.replace(temporary, output)
PY
}

wait_for_yolo_inference_health() {
  local output="$1"
  local timeout_seconds="${2:-90}"
  local deadline=$((SECONDS + timeout_seconds))
  local python_bin
  python_bin="$(observer_evidence_python)"
  while ((SECONDS < deadline)); do
    if capture_string_topic "$yolo_observer_health_topic" "$output" 4 && \
      "$python_bin" - "$output" <<'PY' >/dev/null 2>&1
import ast
import json
import sys
from pathlib import Path

raw = "\n".join(
    line for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
    if line.strip() != "---"
).strip()
try:
    payload = json.loads(raw)
except json.JSONDecodeError:
    decoded = ast.literal_eval(raw)
    payload = json.loads(decoded) if isinstance(decoded, str) else decoded
signals = payload.get("signals") if isinstance(payload, dict) else None
ready = (
    isinstance(signals, dict)
    and signals.get("model_loaded") is True
    and signals.get("detector_alive") is True
    and signals.get("last_frame_age_s") is not None
    and float(signals.get("fps") or 0.0) > 0.0
)
raise SystemExit(0 if ready else 1)
PY
    then
      return 0
    fi
    if [[ -n "$yolo_observer_pid" ]] && ! kill -0 "$yolo_observer_pid" >/dev/null 2>&1; then
      return 1
    fi
    sleep 1
  done
  return 1
}

write_yolo_observer_evidence() {
  local inventory_capture="$1"
  local health_capture="$2"
  local catalog_capture="$3"
  local python_bin
  python_bin="$(observer_evidence_python)"
  "$python_bin" - \
    "$log_dir/yolo_inference_readiness.json" \
    "$inventory_capture" \
    "$health_capture" \
    "$catalog_capture" \
    "$yolo_observer_contract" \
    "$scenario" \
    "$yolo_observer_device" \
    "$yolo_observer_model" \
    "$yolo_observer_weights" <<'PY'
from __future__ import annotations

import ast
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

(
    output_raw,
    inventory_raw,
    health_raw,
    catalog_raw,
    contract_raw,
    scenario,
    device,
    model,
    weights_raw,
) = sys.argv[1:]


def load_ros_string(path_raw: str) -> dict[str, Any]:
    raw = "\n".join(
        line
        for line in Path(path_raw).read_text(encoding="utf-8").splitlines()
        if line.strip() != "---"
    ).strip()
    try:
        value: Any = json.loads(raw)
    except json.JSONDecodeError:
        value = ast.literal_eval(raw)
        if isinstance(value, str):
            value = json.loads(value)
    if not isinstance(value, dict):
        raise ValueError(f"payload ROS no es objeto JSON: {path_raw}")
    return value


output = Path(output_raw)
weights = Path(weights_raw).expanduser().resolve()
inventory = load_ros_string(inventory_raw)
health = load_ros_string(health_raw)
catalog = load_ros_string(catalog_raw)
contract = json.loads(Path(contract_raw).read_text(encoding="utf-8"))
signals = health.get("signals") if isinstance(health.get("signals"), dict) else {}
visualization = (
    health.get("visualization")
    if isinstance(health.get("visualization"), dict)
    else {}
)
yolo_detections = (
    inventory.get("detections") if isinstance(inventory.get("detections"), list) else []
)
catalog_detections = (
    catalog.get("detections") if isinstance(catalog.get("detections"), list) else []
)
forbidden = set(contract["reconciliation"]["forbidden_fields"])
spatial_leaks = sorted(
    {
        key
        for item in yolo_detections
        if isinstance(item, dict)
        for key in item
        if key in forbidden
    }
)


def classes(items: list[Any]) -> set[str]:
    return {
        str(item.get("object_class")).strip().lower()
        for item in items
        if isinstance(item, dict) and str(item.get("object_class") or "").strip()
    }


yolo_classes = classes(yolo_detections)
catalog_classes = classes(catalog_detections)
frames_minimum = 2 if float(signals.get("fps") or 0.0) > 0.0 else 0
checks = {
    "identity_is_yolo_inference": contract.get("identity") == "yolo_inference",
    "model_loaded": signals.get("model_loaded") is True,
    "detector_alive": signals.get("detector_alive") is True,
    "frame_received": signals.get("last_frame_age_s") is not None,
    "inference_observed": frames_minimum > 0,
    "inventory_is_2d": inventory.get("mode") == "detecting_2d",
    "inventory_source_is_yolo": str(inventory.get("source") or "").startswith("yolo"),
    "motion_target_not_ready": health.get("motion_target_ready") is False,
    "no_spatial_fields": not spatial_leaks,
    "catalog_is_authoritative": catalog.get("source")
    == "simulated_orbital_camera_ground_truth",
    "backend_matches_selected_profile": health.get("backend") == model,
    "annotated_stream_declared": (
        visualization.get("annotated_enabled") is True
        and visualization.get("annotated_topic")
        == contract["outputs"]["annotated_image_topic"]
        and visualization.get("last_error") is None
    ),
}
failures = sorted(name for name, passed in checks.items() if not passed)
payload = {
    "schema": "tfg.simulation.yolo-observer-readiness.v1",
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "ok": not failures,
    "identity": "yolo_inference",
    "scenario": scenario,
    "observer_ready": not failures,
    "camera": contract["camera"],
    "outputs": contract["outputs"],
    "runtime": {
        "backend": health.get("backend"),
        "device": device,
        "model_profile": model,
        "weights": str(weights),
        "weights_sha256": hashlib.sha256(weights.read_bytes()).hexdigest(),
        "model_loaded": signals.get("model_loaded"),
        "detector_alive": signals.get("detector_alive"),
        "frames_received_minimum": frames_minimum,
        "inferences_observed_minimum": frames_minimum,
        "fps": signals.get("fps"),
        "last_frame_age_s": signals.get("last_frame_age_s"),
        "detection_count": signals.get("detection_count"),
        "inventory_detection_count": len(yolo_detections),
        "max_confidence": signals.get("max_confidence"),
    },
    "authority": contract["authority"],
    "reconciliation": {
        "strategy": contract["reconciliation"]["strategy"],
        "identity_binding": False,
        "catalog_source": catalog.get("source"),
        "yolo_source": inventory.get("source"),
        "matched_classes": sorted(catalog_classes & yolo_classes),
        "catalog_only_classes": sorted(catalog_classes - yolo_classes),
        "yolo_only_classes": sorted(yolo_classes - catalog_classes),
        "spatial_fields_rejected": spatial_leaks,
        "note": (
            "La coincidencia por clase/color es observabilidad. Las poses, IDs y "
            "goals proceden exclusivamente del catalogo geometrico."
        ),
    },
    "fallback": {
        "active": False,
        "label": "catalog_geometry_fallback",
        "source": "simulated_orbital_camera_ground_truth",
    },
    "checks": checks,
    "failures": failures,
}
output.parent.mkdir(parents=True, exist_ok=True)
temporary = output.with_suffix(".json.tmp")
temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
os.replace(temporary, output)
raise SystemExit(0 if payload["ok"] else 1)
PY
}

handle_yolo_observer_failure() {
  local reason="$1"
  yolo_observer_status="catalog_fallback"
  yolo_observer_reason="$reason"
  stop_yolo_observer_process
  write_yolo_fallback_evidence "$reason"
  echo "[WARN] Observador YOLO no listo: $reason" >&2
  echo "[WARN] Fallback visible: catalog_geometry_fallback; no se aparenta YOLO." >&2
  if [[ "$yolo_observer_mode" == "required" ]]; then
    return 1
  fi
  return 0
}

start_yolo_observer() {
  local health_capture="$log_dir/yolo_inference_health.txt"
  local inventory_capture="$log_dir/yolo_inference_inventory.txt"
  local catalog_capture="$log_dir/catalog_geometry_inventory.txt"
  local observer_pythonpath="$yolo_observer_site_dir:${PYTHONPATH:-}"

  if [[ "$yolo_observer_enabled" != "yes" ]]; then
    write_yolo_fallback_evidence "$yolo_observer_reason"
    return 0
  fi
  if ! wait_for_topic_publisher "$yolo_observer_image_topic" 30 || \
    ! wait_for_topic_publisher "$yolo_observer_camera_info_topic" 30; then
    handle_yolo_observer_failure "gazebo_orbital_camera_topics_unavailable"
    return $?
  fi

  echo "[TFG] Arrancando YOLO26 local sobre frames orbitales reales de Gazebo..."
  start_background YOLO_SIM_PID "$log_dir/yolo_inference.log" \
    env PYTHONNOUSERSITE=1 PYTHONPATH="$observer_pythonpath" \
    ros2 launch perception_bridge perception_bridge.launch.py \
      config:="$yolo_observer_config" \
      deployment_profile:=SIMULATION \
      backend:=yolo26 \
      model:="$yolo_observer_model" \
      weights_path:="$yolo_observer_weights" \
      device:="$yolo_observer_device" \
      image_topic:="$yolo_observer_image_topic" \
      depth_topic:=/tfg/perception/yolo_inference/depth_unavailable \
      camera_info_topic:="$yolo_observer_camera_info_topic" \
      camera_frame:=tfg_orbital_camera_optical_frame \
      camera_source_mode:=external_rgbd_map \
      camera_alias:=yolo_inference_sim_orbital \
      camera_map_revision:="simulation_${scenario}" \
      depth_aligned_to_color:=false \
      lidar_enabled:=false \
      lidar_calibration_validated:=false \
      node_name:=yolo_inference \
      inventory_output_topic:="$yolo_observer_inventory_topic" \
      health_output_topic:="$yolo_observer_health_topic" \
      annotated_output_topic:="$yolo_observer_annotated_topic" \
      annotated_enabled:=true
  yolo_observer_pid="$last_started_pid"

  if ! wait_for_topic_publisher "$yolo_observer_inventory_topic" 90 || \
    ! wait_for_topic_publisher "$yolo_observer_health_topic" 90 || \
    ! wait_for_topic_publisher "$yolo_observer_annotated_topic" 90 || \
    ! wait_for_yolo_inference_health "$health_capture" 90; then
    tail -80 "$log_dir/yolo_inference.log" >&2 || true
    handle_yolo_observer_failure "model_or_real_frame_inference_not_ready"
    return $?
  fi
  if ! capture_string_topic "$yolo_observer_inventory_topic" "$inventory_capture" 15 || \
    ! capture_string_topic /tfg/perception/detections "$catalog_capture" 15; then
    handle_yolo_observer_failure "observer_or_catalog_evidence_missing"
    return $?
  fi
  if ! write_yolo_observer_evidence \
    "$inventory_capture" "$health_capture" "$catalog_capture"; then
    handle_yolo_observer_failure "observer_evidence_contract_failed"
    return $?
  fi
  yolo_observer_status="ready_2d"
  yolo_observer_reason=""
  echo "[PASS] YOLO real procesa $yolo_observer_image_topic como observador 2D."
  echo "[PASS] Imagen anotada: $yolo_observer_annotated_topic"
  echo "[PASS] Evidencia: $log_dir/yolo_inference_readiness.json"
  echo "[PASS] Geometria/IDs: simulated_orbital_camera_ground_truth (sin cambios)."
}

build_gateway_image() {
  local build_log="$log_dir/docker_build.log"
  local build_status
  local -a build_args=(--release-only)
  if [[ "$stop_compose_project" == "yes" ]]; then
    build_args+=(--stop-compose-project)
  fi
  : >"$build_log"
  setsid env TFG_SOURCE_FINGERPRINT="$gateway_source_fingerprint" \
    timeout --foreground -s TERM -k 15 "${gateway_build_timeout}s" \
    bash "$repo_root/scripts/build_docker_stack.sh" "${build_args[@]}" >"$build_log" 2>&1 &
  gateway_build_pid="$!"
  record_release_owned_pid GATEWAY_BUILD_PID "$gateway_build_pid" || true
  while kill -0 "$gateway_build_pid" >/dev/null 2>&1; do
    sleep "$gateway_build_heartbeat"
    if kill -0 "$gateway_build_pid" >/dev/null 2>&1; then
      echo "[TFG] PROGRESO: build gateway sigue activo. Log: $build_log"
      tail -n 1 "$build_log" | sed 's/^/  ultimo: /' || true
    fi
  done
  set +e
  wait "$gateway_build_pid"
  build_status="$?"
  set -e
  gateway_build_pid=""
  if (( build_status != 0 )); then
    echo "[FAIL] No se pudo construir la imagen del gateway. Ultimas lineas:" >&2
    tail -n 80 "$build_log" >&2 || true
    return "$build_status"
  fi
}

wait_for_ros_service() {
  local service_name="$1"
  local timeout_seconds="${2:-120}"
  local deadline=$((SECONDS + timeout_seconds))
  while (( SECONDS < deadline )); do
    if timeout --kill-after=1s 4 ros2 service list 2>/dev/null | grep -Fx "$service_name" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  echo "No aparecio el servicio ROS $service_name." >&2
  echo "Si UFW esta activo, ejecuta: ./scripts/configure_ros_sim_network.sh --auto" >&2
  return 1
}

wait_for_ros_action() {
  local action_name="$1"
  local timeout_seconds="${2:-120}"
  local deadline=$((SECONDS + timeout_seconds))
  while (( SECONDS < deadline )); do
    if timeout --kill-after=1s 4 ros2 action list 2>/dev/null | grep -Fx "$action_name" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  echo "No aparecio la accion ROS $action_name." >&2
  return 1
}

wait_for_ros_topic_once() {
  local topic_name="$1"
  local timeout_seconds="${2:-30}"
  timeout --kill-after=1s "$timeout_seconds" ros2 topic echo --once "$topic_name" >/dev/null 2>&1
}

wait_for_topic_publisher() {
  local topic_name="$1"
  local timeout_seconds="${2:-45}"
  local deadline=$((SECONDS + timeout_seconds))
  local topic_info=""
  while (( SECONDS < deadline )); do
    topic_info="$(timeout --kill-after=1s 4 ros2 topic info "$topic_name" 2>/dev/null || true)"
    if grep -Eq 'Publisher count: [1-9]' <<<"$topic_info"; then
      return 0
    fi
    sleep 1
  done
  echo "No aparecio publisher activo en $topic_name." >&2
  if [[ -n "$topic_info" ]]; then
    echo "$topic_info" >&2
  fi
  return 1
}

wait_for_safe_cmd_vel_subscription() {
  # El robot (diff_drive) se suscribe a /cmd_vel_safe, la salida filtrada por
  # collision_monitor. Confirmar esa suscripcion valida que el spawn y el
  # plugin estan vivos en la cadena fail-closed correcta.
  local timeout_seconds="${1:-45}"
  local deadline=$((SECONDS + timeout_seconds))
  local topic_info=""
  while (( SECONDS < deadline )); do
    topic_info="$(timeout --kill-after=1s 4 ros2 topic info /cmd_vel_safe 2>/dev/null || true)"
    if grep -Eq 'Subscription count: [1-9]' <<<"$topic_info"; then
      return 0
    fi
    sleep 1
  done
  echo "El robot no esta suscrito a /cmd_vel_safe; revisa el remapeo del diff_drive." >&2
  if [[ -n "$topic_info" ]]; then
    echo "$topic_info" >&2
  fi
  return 1
}

publish_initial_pose() {
  timeout --signal=KILL 5 ros2 topic pub --once /initialpose geometry_msgs/msg/PoseWithCovarianceStamped \
    "{header: {frame_id: map}, pose: {pose: {position: {x: ${robot_x}, y: ${robot_y}, z: 0.0}, orientation: {w: 1.0}}}}" \
    >"$log_dir/initial_pose.log" 2>&1 || true
}

spawn_sim_robot() {
  echo "[TFG] Insertando $robot_display_name en Gazebo..."
  if ! timeout --foreground 45 ros2 run gazebo_ros spawn_entity.py \
    -entity "$robot_name" \
    -file "$robot_sdf" \
    -timeout 35 \
    -x "$robot_x" \
    -y "$robot_y" \
    -z 0.01 \
    -Y "$robot_yaw" \
    >"$log_dir/robot_spawn.log" 2>&1; then
    echo "[FAIL] Gazebo no pudo insertar $robot_display_name." >&2
    tail -80 "$log_dir/robot_spawn.log" >&2 || true
    return 1
  fi
  if ! wait_for_topic_publisher /odom 75 || ! wait_for_safe_cmd_vel_subscription 75; then
    echo "[FAIL] El robot simulado fue insertado, pero no publica /odom o no consume /cmd_vel_safe." >&2
    tail -80 "$log_dir/robot_spawn.log" >&2 || true
    tail -120 "$log_dir/gazebo_server.log" >&2 || true
    return 1
  fi
  if ! wait_for_ros_topic_once /odom 12; then
    echo "[WARN] /odom tiene publisher activo, pero no se recibio muestra antes del timeout corto; se continua porque Gazebo ya anuncio odometria." >&2
  fi
  echo "[PASS] $robot_display_name publica /odom y recibe /cmd_vel_safe (cadena fail-closed)."
}

spawn_sim_visual_arm() {
  if [[ -z "$arm_visual_entity" ]]; then
    return 0
  fi
  if [[ ! -f "$arm_visual_sdf" ]]; then
    echo "[FAIL] No existe el modelo visual aislado del brazo: $arm_visual_sdf" >&2
    return 1
  fi
  echo "[TFG] Insertando brazo visual SIM aislado del chasis..."
  if ! timeout --foreground 30 ros2 run gazebo_ros spawn_entity.py \
    -entity "$arm_visual_entity" \
    -file "$arm_visual_sdf" \
    -timeout 25 \
    -x "$robot_x" \
    -y "$robot_y" \
    -z 0.01 \
    -Y "$robot_yaw" \
    >"$log_dir/arm_visual_spawn.log" 2>&1; then
    echo "[FAIL] Gazebo no pudo insertar el brazo visual SIM aislado." >&2
    tail -80 "$log_dir/arm_visual_spawn.log" >&2 || true
    return 1
  fi
  echo "[PASS] Brazo visual SIM insertado como entidad sin contacto: $arm_visual_entity."
}

spawn_semantic_props() {
  local entity_name="$1"
  local sdf_path="$2"
  local spawn_log="$log_dir/${entity_name}_spawn.log"
  if ! timeout --foreground 25 ros2 run gazebo_ros spawn_entity.py \
    -entity "$entity_name" \
    -file "$sdf_path" \
    -timeout 20 \
    >"$spawn_log" 2>&1; then
    echo "[FAIL] Gazebo no pudo insertar entidad requerida: $entity_name" >&2
    echo "       SDF: $sdf_path" >&2
    tail -80 "$spawn_log" >&2 || true
    return 1
  fi
}

spawn_semantic_scene() {
  local object_sdf entity_name
  echo "[TFG] Insertando escena estatica y objetos interactuables en Gazebo..."
  spawn_semantic_props "tfg_demo_stations" "$semantic_props"
  for object_sdf in "${semantic_object_sdfs[@]}"; do
    entity_name="${object_sdf%.sdf}"
    if [[ ! "$entity_name" =~ ^tfg_object_[A-Za-z0-9_]+$ ]]; then
      echo "[FAIL] Nombre de objeto SDF invalido: $object_sdf" >&2
      return 1
    fi
    spawn_semantic_props "$entity_name" "$semantic_objects_dir/$object_sdf"
  done
  echo "[PASS] Escena estatica y ${#semantic_object_sdfs[@]} objetos interactuables insertados en Gazebo."
}

wait_http_ready() {
  local timeout_seconds="${1:-180}"
  local deadline=$((SECONDS + timeout_seconds))
  while (( SECONDS < deadline )); do
    if curl -fsS "http://127.0.0.1:${port}/api/health" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  echo "Voice Gateway no respondio en http://127.0.0.1:${port}/api/health." >&2
  return 1
}

echo
echo "[TFG] Demo voz + Go2 visual/Nav2"
echo "[TFG] Repo: $repo_root"
echo "[TFG] Backend voz: $backend"
echo "[TFG] Escenario seleccionado: $scenario"
echo "[TFG] Perfil de robot: $robot_profile"
echo "[TFG] Robot: $robot_display_name"
echo "[TFG] Robot SDF: $robot_sdf"
echo "[TFG] RViz config: $rviz_config"
echo "[TFG] Escenario: $semantic_props"
echo "[TFG] Objetos cinemáticos: $semantic_objects_dir (${#semantic_object_sdfs[@]})"
echo "[TFG] Mundo Gazebo: $gazebo_world"
echo "[TFG] Mapa Nav2: $nav_map"
echo "[TFG] Logs: $log_dir"
echo "[TFG] ROS_DOMAIN_ID: $ROS_DOMAIN_ID (simulacion aislada)"
echo "[TFG] ROS_LOCALHOST_ONLY: $ROS_LOCALHOST_ONLY"
echo "[TFG] CYCLONEDDS_URI: ${CYCLONEDDS_URI:-<CycloneDDS por defecto>}"
echo "[TFG] TTS: $VOICE_GATEWAY_TTS_BACKEND"
echo "[TFG] GAZEBO_MODEL_PATH: $GAZEBO_MODEL_PATH"
echo "[TFG] YOLO observador: $yolo_observer_mode"
echo

configure_yolo_observer
if [[ "$yolo_observer_enabled" == "yes" ]]; then
  echo "[PASS] YOLO preparado: pesos locales, Ultralytics aislado, device=$yolo_observer_device."
fi

# --force-clean stops the previous runtime, including its local semantic model.
# Warm the promoted model only after that cleanup so the new gateway inherits a
# reachable, loaded local fallback before the simulation services start.
if [[ "${TFG_SEMANTIC_LOCAL_AUTOSTART:-0}" =~ ^(1|true|yes)$ ]]; then
  if ! "$repo_root/scripts/start_local_semantic_model.sh" --quiet; then
    echo "[WARN] Modelo semantico local no disponible; rules y Gemini opcional siguen activos." >&2
  fi
fi

cd "$repo_root/ros2_ws"
colcon build --symlink-install --packages-up-to \
  voice_gateway bringup mock_hw perception_bridge
set +u
# shellcheck disable=SC1091
source "$repo_root/ros2_ws/install/setup.bash"
set -u

echo "[TFG] Arrancando Gazebo de forma controlada..."
# shellcheck disable=SC1091
source "$repo_root/scripts/lib/ros2_cli_daemon.sh"
tfg_reset_ros2_cli_daemon
sleep 1
start_background GAZEBO_SERVER_PID "$log_dir/gazebo_server.log" \
  env LIBGL_ALWAYS_SOFTWARE="${TFG_GAZEBO_SERVER_SOFTWARE_RENDERING:-1}" \
  gzserver --verbose -s libgazebo_ros_init.so -s libgazebo_ros_factory.so "$gazebo_world"
wait_for_ros_service "/spawn_entity" 40
wait_for_ros_service "/tfg/sim/set_entity_state" 40
wait_for_ros_service "/tfg/sim/get_entity_state" 40
echo "[PASS] Gazebo factory listo: /spawn_entity disponible."
echo "[PASS] Gazebo state listo: /tfg/sim/set_entity_state disponible."
echo "[PASS] Gazebo readback listo: /tfg/sim/get_entity_state disponible."

spawn_sim_robot
spawn_sim_visual_arm
spawn_semantic_scene

echo "[TFG] Arrancando descripcion del robot y Nav2..."
start_background ROBOT_STATE_PUBLISHER_PID "$log_dir/robot_state_publisher.log" \
  ros2 launch bringup "$state_publisher_launch" use_sim_time:=true

start_background NAV2_PID "$log_dir/nav2.log" ros2 launch nav2_bringup bringup_launch.py \
  map:="$nav_map" \
  params_file:="$nav_params" \
  use_sim_time:=true \
  autostart:=true \
  use_composition:=False \
  slam:=False

start_background KEEPOUT_MASK_PID "$log_dir/keepout_mask.log"   ros2 run nav2_map_server map_server --ros-args -r __node:=keepout_mask_server   -p use_sim_time:=true -p yaml_filename:="$repo_root/config/maps/tfg_semantic_demo_keepout.yaml"   -p topic_name:=/keepout_filter_mask -p frame_id:=map

start_background FILTER_INFO_PID "$log_dir/costmap_filter_info.log"   ros2 run nav2_map_server costmap_filter_info_server --ros-args -r __node:=costmap_filter_info_server   -p use_sim_time:=true -p type:=0 -p filter_info_topic:=/costmap_filter_info   -p mask_topic:=/keepout_filter_mask -p base:=0.0 -p multiplier:=1.0

start_background COLLISION_MONITOR_PID "$log_dir/collision_monitor.log"   ros2 run nav2_collision_monitor collision_monitor --ros-args   --params-file "$repo_root/config/nav2/collision_monitor_tfg.yaml"   -p use_sim_time:=true

start_background FILTER_LIFECYCLE_PID "$log_dir/filters_lifecycle.log"   ros2 run nav2_lifecycle_manager lifecycle_manager --ros-args -r __node:=lifecycle_manager_filters   -p use_sim_time:=true -p autostart:=true -p bond_timeout:=0.0   -p "node_names:=['keepout_mask_server','costmap_filter_info_server','collision_monitor']"

echo "[TFG] Esperando a que collision_monitor active la cadena cmd_vel_safe..."
if ! wait_for_topic_publisher /cmd_vel_safe 60; then
  echo "[FAIL] collision_monitor no publica /cmd_vel_safe: la cadena fail-closed no esta lista." >&2
  tail -40 "$log_dir/collision_monitor.log" >&2 || true
  tail -40 "$log_dir/filters_lifecycle.log" >&2 || true
  exit 1
fi
echo "[PASS] cadena fail-closed lista: collision_monitor publica /cmd_vel_safe."

echo "[TFG] Publicando pose inicial para activar localizacion AMCL..."
sleep 2
publish_initial_pose
wait_for_ros_action "/navigate_to_pose" 90
echo "[PASS] Nav2 operativo y pose inicial publicada."

echo "[TFG] Arrancando orquestador HRI y adaptador de simulacion Go2/Nav2..."
start_background HRI_PID "$log_dir/hri_adapter.log" \
  ros2 launch bringup voice_nav2_sim_demo.launch.py \
  command_log_path:="$repo_root/var/mock_hw/command_log.jsonl" \
  scenario:="$scenario"

wait_for_ros_service "/hri/submit_high_level_command"
wait_for_ros_topic_once "/tfg/sim_demo/scene" 30
wait_for_ros_topic_once "/tfg/sim_demo/arm_mock" 30
wait_for_ros_topic_once "/tfg/sim_demo/front_camera/image_raw" 30
echo "[PASS] RViz recibe escena, brazo mock y camaras mock del contrato sustituible."

start_yolo_observer
{
  printf 'export TFG_SIM_YOLO_OBSERVER_STATUS=%q\n' "$yolo_observer_status"
  printf 'export TFG_SIM_YOLO_OBSERVER_REASON=%q\n' "$yolo_observer_reason"
  printf 'export TFG_SIM_YOLO_INVENTORY_TOPIC=%q\n' "$yolo_observer_inventory_topic"
  printf 'export TFG_SIM_YOLO_HEALTH_TOPIC=%q\n' "$yolo_observer_health_topic"
  printf 'export TFG_SIM_YOLO_ANNOTATED_TOPIC=%q\n' "$yolo_observer_annotated_topic"
  printf 'export TFG_SIM_GEOMETRY_AUTHORITY=%q\n' "simulated_orbital_camera_ground_truth"
} >>"$runtime_env"

if [[ "$gui" == "yes" ]]; then
  echo "[TFG] Abriendo Gazebo y RViz tras validar el backend de simulacion..."
  start_background GAZEBO_CLIENT_PID "$log_dir/gazebo_client.log" gzclient
  start_background RVIZ_PID "$log_dir/rviz2.log" rviz2 -d "$rviz_config" --ros-args -p use_sim_time:=true
fi

cd "$repo_root"
gateway_source_fingerprint="$(tfg_gateway_source_fingerprint "$repo_root")"
gateway_image_fingerprint="$(
  docker image inspect \
    --format '{{ index .Config.Labels "io.tfg.source-fingerprint" }}' \
    "$TFG_RELEASE_IMAGE" 2>/dev/null || true
)"
gateway_rebuild_reason=""
if [[ "$rebuild_gateway" == "yes" ]]; then
  gateway_rebuild_reason="solicitado por --rebuild-gateway"
elif ! docker image inspect "$TFG_RELEASE_IMAGE" >/dev/null 2>&1; then
  gateway_rebuild_reason="imagen local ausente"
elif [[ "$gateway_image_fingerprint" != "$gateway_source_fingerprint" ]]; then
  gateway_rebuild_reason="huella de codigo obsoleta"
fi

if [[ -n "$gateway_rebuild_reason" ]]; then
  echo "[TFG] Construyendo imagen del gateway: $gateway_rebuild_reason."
  build_gateway_image
else
  echo "[PASS] Imagen del gateway alineada con el codigo actual: $gateway_source_fingerprint"
fi

echo "[TFG] Arrancando Voice Gateway en Docker host-network..."
docker compose -f "$repo_root/compose/compose.yaml" --profile hw-release up -d voice-gateway-hw-release >"$log_dir/voice_gateway_docker.log" 2>&1
while IFS= read -r container_id; do
  record_release_owned_container "$container_id"
done < <(
  docker compose -f "$repo_root/compose/compose.yaml" --profile hw-release \
    ps -q voice-gateway-hw-release 2>/dev/null
)
gateway_timeout="180"
if [[ "$backend" == "whisper" ]]; then
  gateway_timeout="360"
  echo "[TFG] ASR Whisper local: cargando el modelo preparado; no se descarga en runtime."
fi
wait_http_ready "$gateway_timeout"

echo
echo "[PASS] Demo lista"
demo_ready="yes"
echo "Centro de Control: $control_center_url"
echo "Diagnostico gateway: http://127.0.0.1:${port}/demo"
echo "Contrato:  http://127.0.0.1:${port}/api/action-contract"
if [[ "$gui" == "yes" ]]; then
  echo "RViz/Gazebo: abiertos en el escritorio Ubuntu"
  if [[ "$rviz_config" == "$rviz_software_config" ]]; then
    echo "RViz:       escena, TF, Nav2, Go2 visual y brazo SIM cargados (perfil software)"
  else
    echo "RViz:       mapa, Nav2, trayectoria, Go2 visual y brazo SIM cargados"
  fi
  echo "Camaras:    displays MOCK frontal y externa cargados en RViz"
else
  echo "Visualizacion: validada en modo headless; abre el launcher de escritorio para RViz/Gazebo"
fi
echo "Logs:      $log_dir"
echo "YOLO 2D:   $yolo_observer_status ($log_dir/yolo_inference_readiness.json)"
echo "Geometria: catalogo orbital simulado autoritativo"
echo "Stop duro: ./scripts/emergency_stop_sim.sh"
echo "Parar:     ./scripts/stop_voice_nav2_demo.sh"

if [[ "$open_browser" == "yes" && "$gui" == "yes" ]]; then
  if command -v curl >/dev/null 2>&1 \
    && curl -fsS --max-time 2 "$control_center_url" >/dev/null; then
    xdg-open "$control_center_url" >/dev/null 2>&1 || true
  else
    echo "[INFO] Demo tecnica lista; /demo no se abre automaticamente."
    echo "[INFO] Entrada de producto: ./scripts/tfg_control_center.sh --start-simulation"
  fi
fi
