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
perception_config="$repo_root/config/perception/yolo26.yaml"
primary_camera_image_topic="/tfg/orbital/color/image_raw"
primary_camera_depth_topic="/tfg/orbital/aligned_depth_to_color/image_raw"
primary_camera_info_topic="/tfg/orbital/color/camera_info"
primary_camera_frame="orbital_color_optical_frame"
primary_camera_calibration_path=""
primary_camera_calibration_sha256=""
primary_camera_calibration_captured_at=""
primary_camera_calibration_max_age_seconds="86400"
primary_camera_driver_package="realsense2_camera"
primary_camera_host_package="ros-humble-realsense2-camera"
primary_camera_autostart="yes"
primary_camera_calibration_state="2d_only"
go2_relay_enabled="no"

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

  La vision primaria es una camara externa fija de laboratorio (default Intel
  RealSense D455). En esta sesion no actuante puede trabajar en inventario 2D
  sin extrinsecos; no crea coordenadas ni goals. Todo perfil con movimiento
  exige calibracion privada valida, fresca y con SHA-256 coincidente. La camara
  frontal Go2 queda pendiente de un relay H.264 validado y nunca alimenta
  YOLO26 ni se asocia a LaserScan. El LiDAR del Go2 conserva su
  autoridad local de obstaculos/seguridad fuera de la asociacion visual.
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
  export TFG_TARGET_MODE="HARDWARE_SAFE_LAB"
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
  relay_image_topic="${TFG_GO2_FRONT_VIDEO_DIAGNOSTIC_IMAGE_TOPIC:-/go2/front_camera/image_raw}"
  primary_camera_image_topic="${TFG_PRIMARY_CAMERA_IMAGE_TOPIC:-/tfg/orbital/color/image_raw}"
  primary_camera_depth_topic="${TFG_PRIMARY_CAMERA_DEPTH_TOPIC:-/tfg/orbital/aligned_depth_to_color/image_raw}"
  primary_camera_info_topic="${TFG_PRIMARY_CAMERA_INFO_TOPIC:-/tfg/orbital/color/camera_info}"
  primary_camera_frame="${TFG_PRIMARY_CAMERA_FRAME_ID:-orbital_color_optical_frame}"
  primary_camera_calibration_path="${TFG_PRIMARY_CAMERA_CALIBRATION_PATH:-}"
  primary_camera_calibration_sha256="${TFG_PRIMARY_CAMERA_CALIBRATION_SHA256:-}"
  primary_camera_calibration_captured_at="${TFG_PRIMARY_CAMERA_CALIBRATION_CAPTURED_AT:-}"
  primary_camera_calibration_max_age_seconds="${TFG_PRIMARY_CAMERA_CALIBRATION_MAX_AGE_SECONDS:-86400}"
  primary_camera_calibration_tf_autostart="yes"
  if ! is_true "${TFG_PRIMARY_CAMERA_CALIBRATION_TF_AUTOSTART:-1}"; then
    primary_camera_calibration_tf_autostart="no"
  fi
  primary_camera_driver_package="${TFG_PRIMARY_CAMERA_DRIVER_PACKAGE:-realsense2_camera}"
  primary_camera_host_package="${TFG_PRIMARY_CAMERA_HOST_PACKAGE:-ros-humble-realsense2-camera}"
  primary_camera_autostart="yes"
  if ! is_true "${TFG_ORBITAL_CAMERA_AUTOSTART:-1}"; then
    primary_camera_autostart="no"
  fi
  perception_config="${TFG_PRIMARY_CAMERA_PERCEPTION_CONFIG:-$repo_root/config/perception/yolo26.yaml}"
  local primary_camera_alias="${TFG_PRIMARY_CAMERA_ALIAS:-primary_orbital_camera}"
  local primary_camera_alias_lower="${primary_camera_alias,,}"
  go2_relay_enabled="no"

  if is_true "${TFG_GO2_FRONT_VIDEO_RELAY_ENABLE:-0}"; then
    echo "[WARN] Relay frontal Go2 omitido: /frontvideostream observado usa H.264 CDR y el relay JPEG heredado no es valido."
    echo "[INFO] La D455 orbital y el flujo de voz read-only continuan; valida primero el decoder H.264 contra el rosbag privado."
  fi
  if is_true "${TFG_PRIMARY_CAMERA_CALIBRATION_VALIDATED:-0}"; then
    primary_camera_calibration_state="validated_pending_integrity_check"
  else
    primary_camera_calibration_state="2d_only"
  fi
  if [[ -z "$primary_camera_image_topic" || -z "$primary_camera_depth_topic" || -z "$primary_camera_info_topic" || -z "$primary_camera_frame" ]]; then
    echo "[FAIL] La camara primaria exige image, depth, CameraInfo y frame explicitos." >&2
    return 1
  fi
  if [[ "$primary_camera_image_topic" == "/frontvideostream" ]] || \
    [[ "$primary_camera_image_topic" == /go2/front_camera/* ]] || \
    [[ "$primary_camera_depth_topic" == /go2/front_camera/* ]] || \
    [[ "$primary_camera_info_topic" == /go2/front_camera/* ]] || \
    [[ "$primary_camera_alias_lower" == *go2* ]] || \
    [[ "$primary_camera_alias_lower" == *front_camera* ]]; then
    echo "[FAIL] La camara frontal Go2 es solo diagnostica y no puede ser la vision primaria." >&2
    return 1
  fi
  if [[ ! -f "$perception_config" ]]; then
    echo "[FAIL] Falta TFG_PRIMARY_CAMERA_PERCEPTION_CONFIG: $perception_config" >&2
    return 1
  fi
  if is_true "${TFG_PERCEPTION_LIDAR_ENABLED:-false}"; then
    echo "[FAIL] Se prohibe asociar bbox de camara externa con LaserScan Go2; LiDAR solo conserva autoridad local de obstaculos/seguridad." >&2
    return 1
  fi

  export TFG_PERCEPTION_IMAGE_TOPIC="$primary_camera_image_topic"
  export TFG_PERCEPTION_DEPTH_TOPIC="$primary_camera_depth_topic"
  export TFG_PERCEPTION_CAMERA_INFO_TOPIC="$primary_camera_info_topic"
  export TFG_PRIMARY_CAMERA_FRAME_ID="$primary_camera_frame"
  export TFG_PERCEPTION_CAMERA_SOURCE_MODE="external_rgbd_map"
  export TFG_PERCEPTION_DEPTH_ALIGNED_TO_COLOR="true"
  export TFG_PRIMARY_CAMERA_ALIAS="$primary_camera_alias"
  export TFG_PRIMARY_CAMERA_MAP_REVISION="${TFG_PRIMARY_CAMERA_MAP_REVISION:-UNSET}"
}

validate_primary_camera_calibration() {
  "$python_bin" - "$primary_camera_calibration_path" "$primary_camera_calibration_sha256" \
    "$primary_camera_calibration_captured_at" "$primary_camera_calibration_max_age_seconds" \
    "${TFG_PRIMARY_CAMERA_CALIBRATION_VALIDATED:-0}" <<'PY'
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import re
import sys
from pathlib import Path


path = Path(sys.argv[1]).expanduser()
expected_sha256 = sys.argv[2].lower()
captured_at_raw = sys.argv[3]
try:
    max_age_seconds = int(sys.argv[4])
except ValueError as exc:
    raise SystemExit("[FAIL] TFG_PRIMARY_CAMERA_CALIBRATION_MAX_AGE_SECONDS debe ser entero positivo.") from exc
validated = sys.argv[5].strip().lower() in {"1", "true", "yes"}
errors: list[str] = []
metadata_present = any((str(path) not in {"", "."}, expected_sha256, captured_at_raw))
if not validated and not metadata_present:
    print("[WARN] Sin extrinsecos map->camera: vision orbital limitada a inventario 2D read-only; sin coordenadas ni goals.")
    raise SystemExit(0)
if not validated:
    errors.append("calibracion parcial: usa TFG_PRIMARY_CAMERA_CALIBRATION_VALIDATED=1 o elimina sus metadatos")
if not path.is_file():
    errors.append("falta TFG_PRIMARY_CAMERA_CALIBRATION_PATH legible")
if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
    errors.append("TFG_PRIMARY_CAMERA_CALIBRATION_SHA256 debe ser SHA-256 hexadecimal")
if max_age_seconds <= 0:
    errors.append("TFG_PRIMARY_CAMERA_CALIBRATION_MAX_AGE_SECONDS debe ser mayor que cero")
try:
    captured_at = datetime.fromisoformat(captured_at_raw.replace("Z", "+00:00"))
    if captured_at.tzinfo is None:
        raise ValueError("sin zona horaria")
except ValueError:
    errors.append("TFG_PRIMARY_CAMERA_CALIBRATION_CAPTURED_AT debe ser ISO-8601 con zona horaria")
    captured_at = None
if path.is_file() and re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
    actual_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual_sha256 != expected_sha256:
        errors.append("SHA-256 del artefacto de calibracion no coincide")
if captured_at is not None and max_age_seconds > 0:
    age_seconds = (datetime.now(timezone.utc) - captured_at.astimezone(timezone.utc)).total_seconds()
    if age_seconds < 0 or age_seconds > max_age_seconds:
        errors.append(f"calibracion caducada ({age_seconds:.0f}s; max={max_age_seconds}s)")
if errors:
    raise SystemExit("[FAIL] Calibracion de camara primaria no apta: " + "; ".join(errors))
print(f"[PASS] Calibracion primaria valida, integra y fresca (max_age={max_age_seconds}s).")
PY
  if is_true "${TFG_PRIMARY_CAMERA_CALIBRATION_VALIDATED:-0}"; then
    primary_camera_calibration_state="validated_map_rgbd"
  else
    primary_camera_calibration_state="2d_only"
  fi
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
  - vision primaria externa: $primary_camera_image_topic (RealSense D455 por defecto)
  - CameraInfo/depth primarios: $primary_camera_info_topic | $primary_camera_depth_topic
  - frame primario: $primary_camera_frame
  - driver primario ROS: $primary_camera_driver_package (host package: $primary_camera_host_package)
  - calibracion primaria: $primary_camera_calibration_state (obligatoria antes de cualquier movimiento)
  - arranque automatico D455: $primary_camera_autostart
  - relay Go2 diagnostico: $go2_relay_enabled ($relay_source_topic -> $relay_image_topic)
  - LiDAR Go2: autoridad local de obstaculos/seguridad; sin asociacion con bbox externa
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
validate_primary_camera_calibration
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

require_primary_camera_driver() {
  if ros2 pkg prefix "$primary_camera_driver_package" >/dev/null 2>&1; then
    echo "[PASS] Driver ROS de camara primaria disponible: $primary_camera_driver_package."
    return 0
  fi
  cat >&2 <<EOF
[FAIL] Falta el paquete ROS de la camara primaria: $primary_camera_driver_package.
[INFO] En este host Ubuntu instala manualmente: sudo apt install $primary_camera_host_package
[INFO] El lanzador no instala paquetes, no modifica el host y no contacta el robot.
EOF
  return 1
}

primary_camera_topic_is_live() {
  timeout --foreground --kill-after=1s 3 \
    ros2 topic echo --once "$primary_camera_info_topic" sensor_msgs/msg/CameraInfo \
    >/dev/null 2>&1
}

start_primary_camera() {
  if primary_camera_topic_is_live; then
    echo "[PASS] Camara orbital ya publica CameraInfo; el lanzador no toma propiedad del proceso."
  elif [[ "$primary_camera_autostart" != "yes" ]]; then
    echo "[FAIL] La D455 no publica y TFG_ORBITAL_CAMERA_AUTOSTART=0." >&2
    return 1
  else
    echo "[TFG] Arrancando D455 orbital host-only bajo /tfg/orbital..."
    nohup setsid "$repo_root/scripts/orbital_realsense_adapter.sh" \
      >"$log_dir/orbital_realsense.log" 2>&1 &
    local camera_pid="$!"
    printf 'ORBITAL_REALSENSE_PID=%s\n' "$camera_pid" >>"$log_dir/pids.env"
    local deadline=$((SECONDS + 40))
    while (( SECONDS < deadline )); do
      if ! kill -0 "$camera_pid" >/dev/null 2>&1; then
        echo "[FAIL] El driver D455 termino durante el arranque; revisa $log_dir/orbital_realsense.log" >&2
        return 1
      fi
      if primary_camera_topic_is_live; then
        break
      fi
      sleep 1
    done
    if ! primary_camera_topic_is_live; then
      echo "[FAIL] La D455 no publico CameraInfo en 40s." >&2
      return 1
    fi
  fi

  if ! "$python_bin" "$repo_root/tools/orbital_realsense_probe.py" \
    --duration 5 --max-samples 75 --min-fps 10 \
    >"$log_dir/orbital_realsense_probe.json"; then
    echo "[FAIL] La sonda RGB-D no supero FPS, depth, CameraInfo o timestamps." >&2
    return 1
  fi
  echo "[PASS] D455 orbital: RGB, depth alineado, CameraInfo y latencia validados."
}

start_validated_orbital_tf() {
  if [[ "$primary_camera_calibration_state" != "validated_map_rgbd" ]]; then
    echo "[INFO] TF orbital omitido: se mantiene inventario 2D read-only sin extrinsecos aceptados."
    return 0
  fi
  if [[ "$primary_camera_calibration_tf_autostart" != "yes" ]]; then
    echo "[WARN] TF orbital validado no iniciado por TFG_PRIMARY_CAMERA_CALIBRATION_TF_AUTOSTART=0." >&2
    return 0
  fi

  local max_age_days
  max_age_days="$("$python_bin" - "$primary_camera_calibration_max_age_seconds" <<'PY'
from __future__ import annotations

import sys

seconds = int(sys.argv[1])
if seconds <= 0:
    raise SystemExit("invalid calibration maximum age")
print(f"{seconds / 86400.0:.12g}")
PY
  )" || {
    echo "[FAIL] No se pudo convertir la vigencia de calibracion para el TF orbital." >&2
    return 1
  }

  echo "[TFG] Publicando solo TF estatico validado $primary_camera_frame <- map..."
  nohup setsid env \
    "PYTHONPATH=$repo_root/ros2_ws/src/bridges/perception_bridge${PYTHONPATH:+:$PYTHONPATH}" \
    "$python_bin" "$repo_root/tools/publish_orbital_calibration_tf.py" \
      --calibration "$primary_camera_calibration_path" \
      --expect-sha256 "$primary_camera_calibration_sha256" \
      --max-age-days "$max_age_days" \
    >"$log_dir/orbital_calibration_tf.log" 2>&1 &
  local tf_pid="$!"
  printf 'ORBITAL_CALIBRATION_TF_PID=%s\n' "$tf_pid" >>"$log_dir/pids.env"
  sleep 1
  if ! kill -0 "$tf_pid" >/dev/null 2>&1; then
    echo "[FAIL] El publicador TF orbital termino durante el arranque; revisa $log_dir/orbital_calibration_tf.log" >&2
    return 1
  fi
  echo "[PASS] TF orbital no actuante activo; YOLO puede validar map->camera sin habilitar metas."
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
require_primary_camera_driver
start_primary_camera
start_validated_orbital_tf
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

echo "[TFG] Arrancando YOLO26 sobre la camara primaria externa calibrada..."
perception_args=(
  --profile HARDWARE_SAFE_LAB
  --backend yolo26
  --config "$perception_config"
  --image-topic "$primary_camera_image_topic"
  --depth-topic "$primary_camera_depth_topic"
  --camera-info-topic "$primary_camera_info_topic"
  --camera-frame "$primary_camera_frame"
  --camera-source-mode external_rgbd_map
  --camera-alias "${TFG_PRIMARY_CAMERA_ALIAS:-primary_orbital_camera}"
  --camera-map-revision "${TFG_PRIMARY_CAMERA_MAP_REVISION:-UNSET}"
  --depth-aligned-to-color true
)
if [[ "$primary_camera_calibration_state" == "validated_map_rgbd" ]]; then
  perception_args+=(--calibration-manifest "$primary_camera_calibration_path")
fi
TFG_PERCEPTION_LOG_DIR="$log_dir" \
TFG_PERCEPTION_PID_FILE="$log_dir/pids.env" \
"$repo_root/scripts/run_yolo26_perception.sh" "${perception_args[@]}" \
  >"$log_dir/yolo26_perception_start.log" 2>&1 || {
    echo "[ERROR] No se pudo arrancar YOLO26. Revisa $log_dir/yolo26_perception_start.log" >&2
    echo "[ERROR] Preparacion esperada: ./scripts/prepare_yolo26_perception.sh" >&2
    exit 4
  }

if [[ "$go2_relay_enabled" == "yes" ]]; then
  echo "[TFG] Arrancando relay Go2 solo para diagnostico, sin CameraInfo ni TF sinteticos..."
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
  nohup ros2 "${relay_args[@]}" >"$log_dir/go2_front_video_relay.log" 2>&1 &
  relay_pid="$!"
  printf 'GO2_FRONT_VIDEO_RELAY_PID=%s\n' "$relay_pid" >>"$log_dir/pids.env"
  echo "[TFG] Esperando relay diagnostico: $relay_source_topic -> $relay_image_topic"
  if wait_for_relay_frame "$relay_pid" 30; then
    echo "[PASS] Relay Go2 diagnostico disponible en $relay_image_topic."
  else
    echo "[WARN] Relay Go2 diagnostico no disponible; la vision primaria externa sigue activa." >&2
  fi
else
  echo "[TFG] Relay de camara Go2 omitido hasta validar el decoder H.264 en replay aislado."
fi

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
