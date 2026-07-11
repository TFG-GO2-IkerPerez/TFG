#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
go2_lab_env="${TFG_ROS_LAB_ENV:-$HOME/.config/tfg/ros_lab.env}"
if [[ -f "$go2_lab_env" ]]; then
  # shellcheck disable=SC1090
  source "$go2_lab_env"
fi
backend="whisper"
interface="${TFG_GO2_INTERFACE:-enp2s0}"
open_browser="yes"
gui="yes"
run_preflight="yes"
run_probe="yes"
run_offline_release="yes"
open_ufw="yes"
port="8000"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/run_go2_lab_safe_voice.sh [opciones]

Opciones:
  --backend mock|whisper|openai   Backend de voz. Default: whisper.
  --interface IFACE               Interfaz Ethernet del Go2. Default: TFG_GO2_INTERFACE o enp2s0.
  --headless                      No abre navegador ni RViz.
  --no-browser                    No abre navegador.
  --no-preflight                  No reconfigura IP/DDS; usa entorno actual.
  --no-probe                      No ejecuta probe_go2_observability.
  --no-open-ufw                   No intenta abrir multicast UFW.
  --skip-offline-release          Omite gate HRI offline solo si un wrapper ya lo ejecuto.

Modo:
  LABORATORIO SEGURO. La interfaz de voz queda en TFG_TARGET_MODE=HARDWARE,
  pero TFG_GO2_REAL_MOTION_ENABLE=0. Movimiento, brazo y navegacion real quedan
  bloqueados. Solo se permite observabilidad, camara, estado y parada/abort como
  flujo logico sin publicar movimiento real.

  La percepcion real YOLO26 se arranca siempre en HARDWARE_SAFE_LAB. Si faltan
  ultralytics o los pesos locales, el arranque falla antes de abrir el panel.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --backend)
      backend="${2:?Falta backend}"
      shift 2
      ;;
    --interface)
      interface="${2:?Falta interfaz}"
      shift 2
      ;;
    --headless)
      gui="no"
      open_browser="no"
      shift
      ;;
    --no-browser)
      open_browser="no"
      shift
      ;;
    --no-preflight)
      run_preflight="no"
      shift
      ;;
    --no-probe)
      run_probe="no"
      shift
      ;;
    --no-open-ufw)
      open_ufw="no"
      shift
      ;;
    --skip-offline-release)
      run_offline_release="no"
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

if [[ -f "$repo_root/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$repo_root/.env"
  set +a
fi
# Hardware-safe sessions use only the prepared offline ASR artifact. User
# credentials remain available from .env, but stale ASR paths cannot replace it.
# shellcheck disable=SC1091
source "$repo_root/scripts/source_prepared_asr_env.sh"
# Hardware-safe sessions must use the same promoted local model evidence as
# simulation; .env cannot replace it with an unvalidated endpoint or artifact.
# shellcheck disable=SC1091
source "$repo_root/scripts/source_prepared_semantic_env.sh"

if [[ "${TFG_SEMANTIC_LOCAL_AUTOSTART:-0}" =~ ^(1|true|yes)$ ]]; then
  if ! "$repo_root/scripts/start_local_semantic_model.sh" --quiet; then
    echo "[WARN] Modelo semantico local no disponible; rules y Gemini opcional siguen activos." >&2
  fi
fi

case "$backend" in
  mock)
    export VOICE_GATEWAY_TRANSCRIBER="mock"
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

if [[ "$gui" == "yes" && -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  echo "[WARN] No hay DISPLAY/WAYLAND_DISPLAY. Se continua en modo headless."
  gui="no"
  open_browser="no"
fi

timestamp="$(date '+%Y%m%d-%H%M%S')"
log_dir="$repo_root/var/go2_lab_safe/$timestamp"
latest_file="$repo_root/var/go2_lab_safe/latest_path.txt"
model_cache_dir="$repo_root/var/cache/huggingface"
mkdir -p \
  "$log_dir" \
  "$model_cache_dir" \
  "$repo_root/var/go2_lab_safe" \
  "$repo_root/var/tts" \
  "$repo_root/var/voice_nav2_demo" \
  "$repo_root/.deps/asr" \
  "$repo_root/.deps/piper"
printf '%s\n' "$log_dir" >"$latest_file"
touch "$log_dir/pids.env"

wait_http_ready() {
  local timeout_seconds="${1:-240}"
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
echo "[TFG] Go2 laboratorio seguro: voz + observabilidad"
echo "[TFG] Repo: $repo_root"
echo "[TFG] Interfaz Go2: $interface"
echo "[TFG] Backend voz: $backend"
echo "[TFG] Movimiento real: BLOQUEADO"
echo "[TFG] Logs: $log_dir"
echo

"$repo_root/scripts/stop_go2_lab_safe_voice.sh" >/dev/null 2>&1 || true
"$repo_root/scripts/stop_voice_nav2_demo.sh" >/dev/null 2>&1 || true

if [[ "$run_offline_release" == "yes" ]]; then
  echo "[TFG] Gate HRI offline previo..."
  "$repo_root/scripts/validate_hri_offline_release.sh" \
    >"$log_dir/hri_offline_release.log" 2>&1
  echo "[PASS] Gate HRI offline validado."
else
  echo "[TFG] Gate HRI offline ya ejecutado por wrapper superior."
fi

if [[ "$run_preflight" == "yes" ]]; then
  preflight_args=(--interface "$interface")
  if [[ "$open_ufw" == "yes" ]]; then
    preflight_args=(--open-ufw "${preflight_args[@]}")
  fi
  echo "[TFG] Preflight Ethernet/DDS Go2: ${preflight_args[*]}"
  "$repo_root/scripts/preflight_go2_ethernet.sh" "${preflight_args[@]}" 2>&1 | tee "$log_dir/preflight_go2_ethernet.log"
fi

# shellcheck disable=SC1091
source "$repo_root/scripts/source_unitree_go2_env.sh"
unset ROS_LOCALHOST_ONLY
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
export TFG_TARGET_MODE=HARDWARE
export TFG_GO2_REAL_MOTION_ENABLE=0
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR=0
export VOICE_GATEWAY_ACTIVITY_ROOT="$repo_root/var/go2_lab_safe/activity"
export VOICE_GATEWAY_DIAGNOSTICS_ROOT="$repo_root/var/diagnostics"
export TFG_REPO_ROOT="$repo_root"
if [[ -z "${VOICE_GATEWAY_TTS_BACKEND:-}" ]]; then
  if [[ -s "$repo_root/.deps/piper/voices/es_ES-davefx-medium.onnx" ]]; then
    export VOICE_GATEWAY_TTS_BACKEND="piper"
  else
    export VOICE_GATEWAY_TTS_BACKEND="piper"
  fi
fi

if [[ "$run_probe" == "yes" ]]; then
  echo "[TFG] Probe Go2 observabilidad (solo lectura)..."
  "$repo_root/scripts/probe_go2_observability.sh" --interface "$interface" --timeout 4 \
    >"$log_dir/probe_go2_observability.log" 2>&1 || {
      echo "[WARN] Probe Go2 no completo. Revisa $log_dir/probe_go2_observability.log"
    }
fi

echo "[TFG] Arrancando percepcion real YOLO26 (obligatoria en HARDWARE_SAFE_LAB)..."
TFG_PERCEPTION_LOG_DIR="$log_dir" \
TFG_PERCEPTION_PID_FILE="$log_dir/pids.env" \
"$repo_root/scripts/run_yolo26_perception.sh" \
  --profile HARDWARE_SAFE_LAB \
  --backend yolo26 \
  --image-topic "${TFG_PERCEPTION_IMAGE_TOPIC:-/frontvideostream}" \
  --depth-topic "${TFG_PERCEPTION_DEPTH_TOPIC:-/camera/depth/image_rect_raw}" \
  --camera-info-topic "${TFG_PERCEPTION_CAMERA_INFO_TOPIC:-/camera/color/camera_info}" \
  >"$log_dir/yolo26_perception_start.log" 2>&1 || {
    echo "[ERROR] No se pudo arrancar YOLO26. Revisa $log_dir/yolo26_perception_start.log" >&2
    echo "[ERROR] Preparacion esperada: ./scripts/prepare_yolo26_perception.sh" >&2
    exit 4
  }

profile="voice"
service="voice-gateway-mock"
case "$backend" in
  whisper)
    profile="asr-whisper"
    service="voice-gateway-whisper"
    ;;
  openai)
    profile="asr-openai"
    service="voice-gateway-openai"
    ;;
esac

if ! docker image inspect tfg/robot-app-dev:local >/dev/null 2>&1; then
  echo "[TFG] Construyendo imagen dev del gateway..."
  bash "$repo_root/scripts/build_docker_stack.sh" >"$log_dir/docker_build.log" 2>&1
fi

echo "[TFG] Arrancando gateway en modo HARDWARE seguro sin orquestador ROS..."
echo "[TFG] TTS: $VOICE_GATEWAY_TTS_BACKEND"
docker compose -f "$repo_root/compose/compose.yaml" --profile "$profile" up -d "$service" \
  >"$log_dir/voice_gateway_docker.log" 2>&1

gateway_timeout="180"
if [[ "$backend" == "whisper" ]]; then
  gateway_timeout="360"
  echo "[TFG] ASR Whisper local: cargando el modelo preparado; no se descarga en runtime."
fi
wait_http_ready "$gateway_timeout"

health_json="$log_dir/health.json"
curl -fsS "http://127.0.0.1:${port}/api/health" | tee "$health_json" >/dev/null

if [[ "$gui" == "yes" ]]; then
  if [[ "$open_browser" == "yes" ]]; then
    echo "[TFG] Abriendo panel de voz seguro..."
    xdg-open "http://127.0.0.1:${port}/demo" >/dev/null 2>&1 || true
  fi
  echo "[TFG] Abriendo RViz Go2 observabilidad/camara en segundo proceso..."
  nohup bash -lc "cd '$repo_root'; ./scripts/go2_rviz_observability.sh --interface '$interface'" \
    >"$log_dir/go2_rviz_observability.log" 2>&1 &
  printf 'GO2_RVIZ_PID=%s\n' "$!" >>"$log_dir/pids.env"
fi

echo
echo "[PASS] Go2 lab safe listo"
echo "Panel voz: http://127.0.0.1:${port}/demo"
echo "Contrato:  http://127.0.0.1:${port}/api/action-contract"
echo "Health:    $health_json"
echo "Modo:      TFG_TARGET_MODE=HARDWARE, TFG_GO2_REAL_MOTION_ENABLE=0"
echo "Stop:      ./scripts/stop_go2_lab_safe_voice.sh"
echo
echo "[IMPORTANTE] En este modo no se envia movimiento real al Go2."
echo "Usalo para voz, parsing, contrato, camara, RViz, rosbag y evidencia previa."
