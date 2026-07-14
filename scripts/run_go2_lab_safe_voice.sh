#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
go2_lab_env="${TFG_ROS_LAB_ENV:-$HOME/.config/tfg/ros_lab.env}"
if [[ -f "$go2_lab_env" ]]; then
  # shellcheck disable=SC1090
  source "$go2_lab_env"
fi
backend="whisper"
interface="${TFG_GO2_INTERFACE:-}"
gate_report="${TFG_GO2_GATE_REPORT_PATH:-$repo_root/var/go2_lab_safe/gate_evidence/report_latest.json}"
gate_max_age_seconds="${TFG_GO2_GATE_MAX_AGE_SECONDS:-900}"
confirmed_readonly="no"
open_browser="yes"
gui="yes"
run_preflight="yes"
run_offline_release="yes"
open_ufw="yes"
dry_run="no"
port="8000"
relay_source_topic="/frontvideostream"
relay_image_topic="/go2/front_camera/image_raw"
unconfigured_depth_topic="/tfg/perception/unconfigured/depth"
unconfigured_camera_info_topic="/tfg/perception/unconfigured/camera_info"
perception_config="$repo_root/config/perception/yolo26.yaml"
perception_depth_topic="$unconfigured_depth_topic"
perception_camera_info_topic="$unconfigured_camera_info_topic"
perception_camera_frame=""

usage() {
  cat <<'EOF'
Uso:
  ./scripts/run_go2_lab_safe_voice.sh [opciones]

Opciones:
  --backend mock|whisper|openai   Backend de voz. Default: whisper.
  --interface IFACE               Interfaz Ethernet del Go2. Obligatoria si TFG_GO2_INTERFACE no existe.
  --gate-report PATH              Informe presencial HARDWARE_SAFE_LAB schema v2. Default: ultimo informe local.
  --confirm-readonly              Confirmacion explicita para ejecucion no interactiva.
  --headless                      No abre navegador ni RViz.
  --no-browser                    No abre navegador.
  --no-preflight                  No reconfigura IP/DDS; usa entorno actual.
  --no-open-ufw                   No intenta abrir multicast UFW.
  --skip-offline-release          Omite gate HRI offline solo si un wrapper ya lo ejecuto.
  --dry-run                       Valida interfaz, gates y percepcion read-only sin iniciar ROS/Docker.

Modo:
  LABORATORIO SEGURO. La interfaz de voz queda en TFG_TARGET_MODE=HARDWARE,
  pero TFG_GO2_REAL_MOTION_ENABLE=0. Movimiento, brazo y navegacion real quedan
  bloqueados. Solo se permite observabilidad, camara, estado y parada/abort como
  flujo logico sin publicar movimiento real.

  Requisitos obligatorios: interfaz existente, informe de gates v2 completo e integro,
  confirmacion del operador y telemetria de estado fresca. Si falta uno, aborta.

  La frescura maxima del informe se configura con TFG_GO2_GATE_MAX_AGE_SECONDS
  (default: 900). Un informe caducado bloquea el arranque.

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
    --gate-report)
      gate_report="${2:?Falta gate report}"
      shift 2
      ;;
    --confirm-readonly)
      confirmed_readonly="yes"
      shift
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
    --no-open-ufw)
      open_ufw="no"
      shift
      ;;
    --skip-offline-release)
      run_offline_release="no"
      shift
      ;;
    --dry-run)
      dry_run="yes"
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

# Anula cualquier capacidad real heredada. El informe presencial solo es
# evidencia y nunca arma publishers.
enforce_non_actuating_environment() {
  export TFG_TARGET_MODE="HARDWARE"
  export TFG_GO2_REAL_MOTION_ENABLE="0"
  export TFG_GO2_REAL_NAV_ENABLE="0"
  export TFG_GO2_REAL_ARM_ENABLE="0"
  export TFG_GO2_REAL_FULL_ENABLE="0"
  export TFG_GO2_COMMAND_TRANSPORT="audit_log"
  export TFG_GO2_ALLOW_SUPERVISED_PUBLISH="0"
  export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="0"
  export VOICE_GATEWAY_MONITOR_ROS_PERCEPTION="1"
  export VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FIRST_BEFORE_CLOUD="1"
}
enforce_non_actuating_environment

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

is_true() {
  case "${1,,}" in
    1|true|yes) return 0 ;;
    *) return 1 ;;
  esac
}

configure_perception_inputs() {
  relay_source_topic="${TFG_GO2_FRONT_VIDEO_SOURCE_TOPIC:-/frontvideostream}"
  local measured_calibration="${TFG_PERCEPTION_MEASURED_CALIBRATION_VALIDATED:-0}"
  local requested_config="${TFG_PERCEPTION_CONFIG:-}"
  local requested_depth="${TFG_PERCEPTION_DEPTH_TOPIC:-}"
  local requested_camera_info="${TFG_PERCEPTION_CAMERA_INFO_TOPIC:-}"
  local requested_camera_frame="${TFG_GO2_FRONT_CAMERA_FRAME_ID:-}"

  perception_config="$repo_root/config/perception/yolo26.yaml"
  perception_depth_topic="$unconfigured_depth_topic"
  perception_camera_info_topic="$unconfigured_camera_info_topic"
  perception_camera_frame=""

  if is_true "$measured_calibration"; then
    if [[ -z "$requested_config" || ! -f "$requested_config" ]]; then
      echo "[FAIL] Calibracion medida declarada sin TFG_PERCEPTION_CONFIG existente." >&2
      return 1
    fi
    if [[ -z "$requested_camera_info" || -z "$requested_camera_frame" ]]; then
      echo "[FAIL] La calibracion medida exige CameraInfo y frame de camara explicitos." >&2
      return 1
    fi
    perception_config="$requested_config"
    perception_camera_info_topic="$requested_camera_info"
    perception_camera_frame="$requested_camera_frame"
    if [[ -n "$requested_depth" ]]; then
      perception_depth_topic="$requested_depth"
    fi
  elif [[ -n "$requested_config" || -n "$requested_depth" || -n "$requested_camera_info" || -n "$requested_camera_frame" ]]; then
    echo "[FAIL] Depth/CameraInfo/TF requieren TFG_PERCEPTION_MEASURED_CALIBRATION_VALIDATED=1." >&2
    return 1
  fi

  if is_true "${TFG_PERCEPTION_LIDAR_ENABLED:-false}"; then
    if ! is_true "${TFG_PERCEPTION_LIDAR_CALIBRATION_VALIDATED:-false}"; then
      echo "[FAIL] LaserScan solicitado sin calibracion LiDAR validada." >&2
      return 1
    fi
    if ! is_true "$measured_calibration"; then
      echo "[FAIL] Fusion LaserScan requiere intrinsecos y TF de calibracion medida." >&2
      return 1
    fi
  fi

  export TFG_PERCEPTION_IMAGE_TOPIC="$relay_image_topic"
  export TFG_PERCEPTION_DEPTH_TOPIC="$perception_depth_topic"
  export TFG_PERCEPTION_CAMERA_INFO_TOPIC="$perception_camera_info_topic"
}

validate_gate_report() {
  local report_path="$1"
  if [[ ! -f "$report_path" ]]; then
    echo "[FAIL] Falta el informe de gates: $report_path" >&2
    echo "[INFO] Genera uno con TFG_GO2_GATE_SESSION=<sesion> ./scripts/go2_lab_day.sh gates-report" >&2
    return 1
  fi
  "$python_bin" - "$report_path" "$repo_root/config/lab/go2_real_adapter_contract.json" "$gate_max_age_seconds" <<'PY'
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import json
import re
import sys
from pathlib import Path


path = Path(sys.argv[1]).expanduser().resolve()
contract_path = Path(sys.argv[2]).resolve()
try:
    max_age_seconds = int(sys.argv[3])
except ValueError as exc:
    raise SystemExit("[FAIL] TFG_GO2_GATE_MAX_AGE_SECONDS debe ser un entero positivo.") from exc
if max_age_seconds <= 0:
    raise SystemExit("[FAIL] TFG_GO2_GATE_MAX_AGE_SECONDS debe ser mayor que cero.")
try:
    report = json.loads(path.read_text(encoding="utf-8"))
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
except (OSError, UnicodeError, json.JSONDecodeError) as exc:
    raise SystemExit(f"[FAIL] Informe o contrato de gates ilegible: {exc}")

expected = {
    "schema": "tfg.go2.gate-report.v2",
    "status": "complete",
    "complete": True,
    "canonical_target_profile": "HARDWARE_SAFE_LAB",
    "all_required_evidence_passed": True,
    "control_publish_remains_disabled": True,
    "activation_effect": "none",
}

errors = [
    f"{key}={report.get(key)!r}, esperado {value!r}"
    for key, value in expected.items()
    if report.get(key) != value
]
profile = report.get("profile") or {}
if profile.get("actuating") is not False:
    errors.append("profile.actuating debe ser false")
required = profile.get("required_gate_ids") or []
expected_required = (
    contract.get("profiles", {})
    .get("HARDWARE_SAFE_LAB", {})
    .get("required_runtime_gates", [])
)
if required != expected_required:
    errors.append("profile.required_gate_ids no coincide con el manifiesto")
if not required:
    errors.append("profile.required_gate_ids esta vacio")
required_results = report.get("required_results")
if not isinstance(required_results, dict):
    errors.append("required_results debe ser un objeto por gate requerido")
else:
    result_ids = set(required_results)
    required_ids = set(expected_required)
    missing_ids = sorted(required_ids - result_ids)
    unexpected_ids = sorted(result_ids - required_ids)
    if missing_ids:
        errors.append("required_results sin gates: " + ", ".join(missing_ids))
    if unexpected_ids:
        errors.append("required_results contiene gates no requeridos: " + ", ".join(unexpected_ids))
    failed_ids = []
    for gate_id in expected_required:
        result = required_results.get(gate_id)
        status = result.get("status") if isinstance(result, dict) else result
        if status != "PASS":
            failed_ids.append(gate_id)
    if failed_ids:
        errors.append("required_results sin PASS: " + ", ".join(failed_ids))

integrity = report.get("integrity")
if not isinstance(integrity, dict):
    errors.append("integrity debe ser un objeto SHA-256")
else:
    algorithm = integrity.get("algorithm")
    claimed_digest = integrity.get("canonical_payload_sha256")
    if algorithm != "sha256":
        errors.append("integrity.algorithm debe ser sha256")
    if not isinstance(claimed_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", claimed_digest):
        errors.append("integrity.canonical_payload_sha256 debe ser un SHA-256 hexadecimal")
    else:
        canonical_payload = {key: value for key, value in report.items() if key != "integrity"}
        actual_digest = hashlib.sha256(
            json.dumps(
                canonical_payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
            ).encode("utf-8")
        ).hexdigest()
        if not hmac.compare_digest(claimed_digest, actual_digest):
            errors.append("integrity.canonical_payload_sha256 no coincide con el informe")

generated_at = report.get("generated_at")
try:
    generated = datetime.fromisoformat(str(generated_at).replace("Z", "+00:00"))
except ValueError:
    errors.append("generated_at debe ser ISO-8601 con zona horaria")
else:
    if generated.tzinfo is None:
        errors.append("generated_at debe incluir zona horaria")
    else:
        age_seconds = (datetime.now(timezone.utc) - generated.astimezone(timezone.utc)).total_seconds()
        if age_seconds < -60:
            errors.append("generated_at esta mas de 60 segundos en el futuro")
        elif age_seconds > max_age_seconds:
            errors.append(
                f"informe caducado ({age_seconds:.0f}s > {max_age_seconds}s)"
            )
if errors:
    raise SystemExit("[FAIL] Informe de gates no apto: " + "; ".join(errors))
print(
    "[PASS] Informe HARDWARE_SAFE_LAB v2 integro y fresco validado: "
    f"{path} (max_age={max_age_seconds}s)"
)
PY
}

show_requirements() {
  local cloud_state="desactivada; rules/local disponibles"
  if [[ -n "${GEMINI_API_KEY:-}" ]]; then
    cloud_state="configurada como recuperacion opcional; clave oculta"
  fi
  cat <<EOF

[TFG] Requisitos de arranque Go2 read-only
  - interfaz Ethernet: ${interface:-NO CONFIGURADA}
  - gate report: $gate_report
  - frescura maxima gate report: ${gate_max_age_seconds}s
  - telemetria fresca: obligatoria antes de abrir el panel
  - movimiento/nav/brazo/full: BLOQUEADOS
  - transporte de comandos: audit_log, publish supervisado=0
  - calibracion odometria/completion: no se consume; esta sesion no actuante no arma SDK2
  - video RGB: $relay_source_topic -> $relay_image_topic
  - CameraInfo: $perception_camera_info_topic
  - depth: $perception_depth_topic
  - semantica: local-first; Gemini $cloud_state
EOF
}

confirm_readonly_start() {
  if [[ "$confirmed_readonly" == "yes" ]]; then
    return 0
  fi
  if [[ ! -t 0 ]]; then
    echo "[FAIL] Falta confirmacion. Usa --confirm-readonly solo tras revisar los requisitos." >&2
    return 1
  fi
  local response=""
  read -r -p "Escribe SOLO LECTURA para continuar sin actuacion fisica: " response
  if [[ "$response" != "SOLO LECTURA" ]]; then
    echo "[FAIL] Confirmacion incorrecta; no se inicia la sesion." >&2
    return 1
  fi
}

configure_perception_inputs
show_requirements
if [[ -z "$interface" ]]; then
  echo "[FAIL] Debes indicar --interface IFACE o configurar TFG_GO2_INTERFACE en $go2_lab_env." >&2
  exit 2
fi
if ! command -v ip >/dev/null 2>&1 || ! ip link show dev "$interface" >/dev/null 2>&1; then
  echo "[FAIL] La interfaz Go2 no existe o no es accesible: $interface" >&2
  exit 2
fi
if [[ "$interface" == "lo" ]]; then
  echo "[FAIL] La interfaz loopback no es valida para el Go2." >&2
  exit 2
fi
validate_gate_report "$gate_report"
confirm_readonly_start

if [[ "$dry_run" == "yes" ]]; then
  echo "[PASS] Dry-run HARDWARE_SAFE_LAB: interfaz, gates y percepcion read-only validados."
  echo "[INFO] No se iniciaron ROS, relay, YOLO, Docker ni publishers de control."
  exit 0
fi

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

wait_for_relay_frame() {
  local relay_pid="$1"
  local timeout_seconds="${2:-30}"
  local deadline=$((SECONDS + timeout_seconds))
  while (( SECONDS < deadline )); do
    if ! kill -0 "$relay_pid" >/dev/null 2>&1; then
      echo "[FAIL] El relay de video Go2 termino antes de publicar imagen." >&2
      return 1
    fi
    if timeout 2 ros2 topic echo --once --field header \
      "$relay_image_topic" sensor_msgs/msg/Image >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  echo "[FAIL] Sin imagen real en $relay_image_topic tras ${timeout_seconds}s." >&2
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
enforce_non_actuating_environment
unset ROS_LOCALHOST_ONLY
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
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

echo "[TFG] Probe Go2 observabilidad con telemetria obligatoria (solo lectura)..."
if ! "$repo_root/scripts/probe_go2_observability.sh" \
  --interface "$interface" --timeout 4 --require-telemetry \
  >"$log_dir/probe_go2_observability.log" 2>&1; then
  echo "[FAIL] Telemetria Go2 ausente o incompleta. Revisa $log_dir/probe_go2_observability.log" >&2
  exit 5
fi
echo "[PASS] Telemetria Go2 fresca validada."

startup_complete="no"
cleanup_failed_start() {
  local exit_code=$?
  if (( exit_code != 0 )) && [[ "$startup_complete" != "yes" ]]; then
    echo "[WARN] Arranque incompleto; cerrando procesos read-only iniciados." >&2
    "$repo_root/scripts/stop_go2_lab_safe_voice.sh" >/dev/null 2>&1 || true
  fi
  return "$exit_code"
}
trap cleanup_failed_start EXIT

echo "[TFG] Compilando relay de video Go2 sin CameraInfo ni TF sinteticos..."
# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"
(
  cd "$repo_root/ros2_ws"
  colcon build --symlink-install --packages-select go2_video_bridge
) >"$log_dir/go2_front_video_relay_build.log" 2>&1
# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

relay_args=(
  run go2_video_bridge go2_front_video_relay
  --ros-args
  -p "source_topic:=$relay_source_topic"
  -p "image_topic:=$relay_image_topic"
)
if [[ -n "$perception_camera_frame" ]]; then
  relay_args+=(-p "frame_id:=$perception_camera_frame")
fi
nohup ros2 "${relay_args[@]}" >"$log_dir/go2_front_video_relay.log" 2>&1 &
relay_pid="$!"
printf 'GO2_FRONT_VIDEO_RELAY_PID=%s\n' "$relay_pid" >>"$log_dir/pids.env"
echo "[TFG] Esperando primera imagen relay: $relay_source_topic -> $relay_image_topic"
wait_for_relay_frame "$relay_pid" 30
echo "[PASS] Relay Go2 publica imagenes reales en $relay_image_topic."

echo "[TFG] Arrancando percepcion real YOLO26 (obligatoria en HARDWARE_SAFE_LAB)..."
TFG_PERCEPTION_LOG_DIR="$log_dir" \
TFG_PERCEPTION_PID_FILE="$log_dir/pids.env" \
"$repo_root/scripts/run_yolo26_perception.sh" \
  --profile HARDWARE_SAFE_LAB \
  --backend yolo26 \
  --config "$perception_config" \
  --image-topic "$relay_image_topic" \
  --depth-topic "$perception_depth_topic" \
  --camera-info-topic "$perception_camera_info_topic" \
  >"$log_dir/yolo26_perception_start.log" 2>&1 || {
    echo "[ERROR] No se pudo arrancar YOLO26. Revisa $log_dir/yolo26_perception_start.log" >&2
    echo "[ERROR] Preparacion esperada: ./scripts/prepare_yolo26_perception.sh" >&2
    exit 4
  }

profile="hw-release"
service="voice-gateway-hw-release"
gateway_override="$log_dir/compose.gateway-readonly.yaml"
cat >"$gateway_override" <<EOF
services:
  voice-gateway-hw-release:
    image: tfg/robot-app-dev:local
    volumes:
      - type: bind
        source: "$repo_root"
        target: /workspace
    environment:
      VOICE_GATEWAY_TRANSCRIBER: "$VOICE_GATEWAY_TRANSCRIBER"
      VOICE_GATEWAY_USE_ROS_ORCHESTRATOR: "0"
      VOICE_GATEWAY_MONITOR_ROS_PERCEPTION: "1"
    command:
      - bash
      - -lc
      - >-
        source /opt/ros/humble/setup.bash &&
        if [ -f /workspace/ros2_ws/install/setup.bash ]; then source /workspace/ros2_ws/install/setup.bash; fi &&
        cd /workspace &&
        python3 -m uvicorn voice_gateway.app:app --host 127.0.0.1 --port 8000
EOF

if ! docker image inspect tfg/robot-app-dev:local >/dev/null 2>&1; then
  echo "[TFG] Construyendo imagen dev del gateway..."
  bash "$repo_root/scripts/build_docker_stack.sh" >"$log_dir/docker_build.log" 2>&1
fi

echo "[TFG] Arrancando gateway en modo HARDWARE seguro sin orquestador ROS..."
echo "[TFG] TTS: $VOICE_GATEWAY_TTS_BACKEND"
docker compose \
  -f "$repo_root/compose/compose.yaml" \
  -f "$gateway_override" \
  --profile "$profile" \
  up -d --no-deps "$service" \
  >"$log_dir/voice_gateway_docker.log" 2>&1

gateway_timeout="180"
if [[ "$backend" == "whisper" ]]; then
  gateway_timeout="360"
  echo "[TFG] ASR Whisper local: cargando el modelo preparado; no se descarga en runtime."
fi
wait_http_ready "$gateway_timeout"

health_json="$log_dir/health.json"
curl -fsS "http://127.0.0.1:${port}/api/health" | tee "$health_json" >/dev/null
"$python_bin" - "$health_json" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path


payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
errors = []
if payload.get("ros_orchestrator") is not False:
    errors.append("ros_orchestrator debe ser false")
if payload.get("ros_command_client_available") is not False:
    errors.append("no debe existir cliente ROS de comandos")
if payload.get("ros_perception_monitoring") is not True:
    errors.append("el monitor ROS de percepcion debe estar activo")
if errors:
    raise SystemExit("[FAIL] Gateway safe mal configurado: " + "; ".join(errors))
print("[PASS] Gateway read-only: monitor de percepcion activo, cliente de comandos ausente.")
PY
startup_complete="yes"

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
echo "Gates:     $gate_report"
echo "Stop:      ./scripts/stop_go2_lab_safe_voice.sh"
echo
echo "[IMPORTANTE] En este modo no se envia movimiento real al Go2."
echo "Usalo para voz, parsing, contrato, camara, RViz, rosbag y evidencia previa."
