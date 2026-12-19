#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
profile="${TFG_TARGET_MODE:-HARDWARE_SAFE_LAB}"
backend="${TFG_PERCEPTION_BACKEND:-yolo26}"
baseline_weights="$repo_root/.deps/perception/yolo26n.pt"
prompted_lab_weights="$repo_root/.deps/perception/yoloe-26s-seg-lab-prompts.pt"
canonical_manifest="$repo_root/.deps/perception/deployment/deployment_manifest.json"
weights="${TFG_YOLO26_WEIGHTS:-}"
model_profile="${TFG_YOLO26_MODEL:-}"
manifest="${TFG_YOLO26_DEPLOYMENT_MANIFEST:-}"
config="$repo_root/config/perception/yolo26.yaml"
log_dir="${TFG_PERCEPTION_LOG_DIR:-$repo_root/var/perception}"
pid_file="${TFG_PERCEPTION_PID_FILE:-$log_dir/pids.env}"
venv_dir="${TFG_YOLO26_VENV:-$repo_root/.deps/perception-venv}"
env_lock="${TFG_YOLO26_ENV_LOCK:-$repo_root/.deps/perception/perception-env-lock.json}"
preload_report="${TFG_YOLO26_PRELOAD_REPORT:-$log_dir/candidate_preload.json}"
startup_evidence="${TFG_YOLO26_STARTUP_EVIDENCE:-$log_dir/startup_readiness.json}"
startup_timeout_s="${TFG_YOLO26_STARTUP_TIMEOUT_S:-45}"
annotated_output_topic="${TFG_PERCEPTION_ANNOTATED_TOPIC:-/tfg/perception/annotated}"
require_annotated="${TFG_PERCEPTION_REQUIRE_ANNOTATED:-false}"
image_topic="${TFG_PERCEPTION_IMAGE_TOPIC:-}"
depth_topic="${TFG_PERCEPTION_DEPTH_TOPIC:-}"
camera_info_topic="${TFG_PERCEPTION_CAMERA_INFO_TOPIC:-}"
camera_frame="${TFG_PRIMARY_CAMERA_FRAME_ID:-}"
base_frame="${TFG_PERCEPTION_BASE_FRAME:-}"
robot_pose_health_topic="${TFG_PERCEPTION_ROBOT_POSE_HEALTH_TOPIC:-}"
robot_pose_max_health_age_s="${TFG_PERCEPTION_ROBOT_POSE_MAX_HEALTH_AGE_S:-1.0}"
scan_topic="${TFG_PERCEPTION_SCAN_TOPIC:-/scan}"
camera_source_mode="${TFG_PERCEPTION_CAMERA_SOURCE_MODE:-}"
camera_alias="${TFG_PRIMARY_CAMERA_ALIAS:-}"
camera_map_revision="${TFG_PRIMARY_CAMERA_MAP_REVISION:-}"
calibration_manifest="${TFG_PRIMARY_CAMERA_CALIBRATION_PATH:-}"
depth_aligned_to_color="${TFG_PERCEPTION_DEPTH_ALIGNED_TO_COLOR:-}"
device="${TFG_YOLO26_DEVICE:-auto}"
lidar_enabled="${TFG_PERCEPTION_LIDAR_ENABLED:-false}"
lidar_calibration_validated="${TFG_PERCEPTION_LIDAR_CALIBRATION_VALIDATED:-false}"
lidar_camera_to_scan_yaw_deg="${TFG_PERCEPTION_LIDAR_CAMERA_YAW_DEG:-0.0}"
synthetic_release="no"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/run_yolo26_perception.sh [opciones]

Opciones:
  --profile HARDWARE_SAFE_LAB|HARDWARE_MICRO_LAB|HARDWARE_MAPPED_LAB|HARDWARE_ARM_LAB|HARDWARE_FULL_LAB|SIMULATION
  --backend yolo26|mock
  --model yolo26n|yolo26s|yoloe26s_lab
  --weights RUTA
  --manifest RUTA
  --config RUTA
  --log-dir RUTA
  --pid-file RUTA
  --image-topic TOPIC
  --depth-topic TOPIC
  --camera-info-topic TOPIC
  --camera-frame FRAME
  --base-frame FRAME
  --robot-pose-health-topic TOPIC
  --robot-pose-max-health-age SEGUNDOS
  --scan-topic TOPIC
  --camera-source-mode co_located|external_rgbd_map
  --camera-alias ALIAS
  --camera-map-revision REVISION
  --calibration-manifest RUTA
  --depth-aligned-to-color true|false
  --device auto|cpu|0|cuda:0
  --lidar
  --lidar-calibration-validated
  --lidar-camera-yaw-deg GRADOS
  --startup-timeout SEGUNDOS
  --startup-evidence RUTA
  --annotated-output-topic TOPIC
  --require-annotated
  --synthetic-release

Regla:
  En perfiles HARDWARE_* el backend mock esta prohibido y yolo26 requiere pesos locales.
  HARDWARE_MICRO/MAPPED/FULL exige ademas un manifiesto de despliegue aceptado.
  HARDWARE_SAFE_LAB puede usar pesos sin manifiesto solo para observacion read-only.
  HARDWARE_ARM_LAB es un alias historico D1 solo simulado: permite observacion de base/camara, no movimiento de brazo.
  Si existe el bundle canonico aceptado, se selecciona y precarga su artefacto PyTorch.
  El arranque solo pasa tras publicar inventario y health en los topicos canonicos.
  La imagen anotada es diagnostica; --require-annotated la convierte en requisito
  unicamente para grabaciones o smokes que necesiten evidencia visual.
  --synthetic-release solo valida contratos offline con SIMULATION + mock; no es evidencia hardware.
  auto usa CUDA solo si el entorno preparado la confirma; en otro caso usa CPU.
  LiDAR no aporta poses hasta activar tambien una calibracion medida y validada.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --profile)
      profile="${2:?Falta perfil}"
      shift 2
      ;;
    --backend)
      backend="${2:?Falta backend}"
      shift 2
      ;;
    --model)
      model_profile="${2:?Falta perfil de modelo}"
      shift 2
      ;;
    --weights)
      weights="${2:?Falta ruta de pesos}"
      shift 2
      ;;
    --manifest)
      manifest="${2:?Falta ruta de manifiesto}"
      shift 2
      ;;
    --config)
      config="${2:?Falta config}"
      shift 2
      ;;
    --log-dir)
      log_dir="${2:?Falta log dir}"
      shift 2
      ;;
    --pid-file)
      pid_file="${2:?Falta pid file}"
      shift 2
      ;;
    --image-topic)
      image_topic="${2:?Falta topic RGB}"
      shift 2
      ;;
    --depth-topic)
      depth_topic="${2:?Falta topic depth}"
      shift 2
      ;;
    --camera-info-topic)
      camera_info_topic="${2:?Falta topic CameraInfo}"
      shift 2
      ;;
    --camera-frame)
      camera_frame="${2:?Falta frame de camara}"
      shift 2
      ;;
    --base-frame)
      base_frame="${2:?Falta frame de base}"
      shift 2
      ;;
    --robot-pose-health-topic)
      robot_pose_health_topic="${2:?Falta topic de health de pose}"
      shift 2
      ;;
    --robot-pose-max-health-age)
      robot_pose_max_health_age_s="${2:?Falta vigencia de health de pose}"
      shift 2
      ;;
    --scan-topic)
      scan_topic="${2:?Falta topic LaserScan}"
      shift 2
      ;;
    --camera-source-mode)
      camera_source_mode="${2:?Falta modo de fuente de camara}"
      shift 2
      ;;
    --camera-alias)
      camera_alias="${2:?Falta alias de camara}"
      shift 2
      ;;
    --camera-map-revision)
      camera_map_revision="${2:?Falta revision de mapa}"
      shift 2
      ;;
    --calibration-manifest)
      calibration_manifest="${2:?Falta manifiesto de calibracion}"
      shift 2
      ;;
    --depth-aligned-to-color)
      depth_aligned_to_color="${2:?Falta booleano de depth alineado}"
      shift 2
      ;;
    --device)
      device="${2:?Falta dispositivo de inferencia}"
      shift 2
      ;;
    --lidar)
      lidar_enabled="true"
      shift
      ;;
    --lidar-calibration-validated)
      lidar_calibration_validated="true"
      shift
      ;;
    --lidar-camera-yaw-deg)
      lidar_camera_to_scan_yaw_deg="${2:?Falta yaw camara-LiDAR}"
      shift 2
      ;;
    --startup-timeout)
      startup_timeout_s="${2:?Falta timeout de startup}"
      shift 2
      ;;
    --startup-evidence)
      startup_evidence="${2:?Falta ruta de evidencia}"
      shift 2
      ;;
    --annotated-output-topic)
      annotated_output_topic="${2:?Falta topic de imagen anotada}"
      shift 2
      ;;
    --require-annotated)
      require_annotated="true"
      shift
      ;;
    --synthetic-release)
      synthetic_release="yes"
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

if [[ "${base_frame,,}" == *_orbital_base && -z "$robot_pose_health_topic" ]]; then
  echo "Un frames.base orbital exige --robot-pose-health-topic fresco y correlacionado." >&2
  exit 2
fi

mkdir -p "$log_dir" "$(dirname "$pid_file")"

if [[ ! "$startup_timeout_s" =~ ^[1-9][0-9]*$ ]]; then
  echo "TFG_YOLO26_STARTUP_TIMEOUT_S debe ser un entero positivo." >&2
  exit 2
fi

write_synthetic_evidence() {
  local audit_report="$1"
  local smoke_log="$2"
  local status="$3"
  local python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
  [[ -x "$python_bin" ]] || python_bin="python3"
  "$python_bin" - "$startup_evidence" "$audit_report" "$smoke_log" "$status" <<'PY'
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

output = Path(sys.argv[1])
audit_path = Path(sys.argv[2])
smoke_path = Path(sys.argv[3])
status = sys.argv[4]
try:
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError):
    audit = {"ok": False, "error": "synthetic audit report missing or invalid"}
payload = {
    "schema": "tfg.yolo26.startup-readiness.v1",
    "scope": "mock_synthetic_release",
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "ok": status == "pass" and audit.get("ok") is True,
    "profile": "SIMULATION",
    "backend": "mock",
    "canonical_topics": {
        "inventory": "/tfg/perception/detections",
        "health": "/tfg/perception/health",
    },
    "contracts_validated": status == "pass" and audit.get("ok") is True,
    "canonical_publication_observed": False,
    "hardware_readiness_evidence": False,
    "hardware_ready": False,
    "audit": audit,
    "smoke_log": str(smoke_path.resolve()),
}
output.parent.mkdir(parents=True, exist_ok=True)
temporary = output.with_suffix(output.suffix + ".tmp")
temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
os.replace(temporary, output)
raise SystemExit(0 if payload["ok"] else 1)
PY
}

if [[ "$synthetic_release" == "yes" ]]; then
  if [[ "$profile" != "SIMULATION" || ! "$backend" =~ ^(mock|fake)$ ]]; then
    echo "--synthetic-release exige --profile SIMULATION --backend mock." >&2
    exit 2
  fi
  synthetic_audit="$log_dir/synthetic_inventory_audit.json"
  synthetic_log="$log_dir/synthetic_release.log"
  synthetic_status="pass"
  if ! TFG_TARGET_MODE=SIMULATION TFG_PERCEPTION_BACKEND=mock \
    "$repo_root/scripts/smoke_perception_inventory.sh" >"$synthetic_log" 2>&1; then
    synthetic_status="fail"
  fi
  if ! "$repo_root/scripts/audit_perception_inventory_contract.sh" \
    --generate-lab-discovery \
    --seed "${TFG_DISCOVERY_SEED:-42}" \
    --min-objects "${TFG_DISCOVERY_MIN_OBJECTS:-8}" \
    --max-objects "${TFG_DISCOVERY_MAX_OBJECTS:-8}" \
    --mode simulation \
    --output-json "$synthetic_audit" >>"$synthetic_log" 2>&1; then
    synthetic_status="fail"
  fi
  if ! write_synthetic_evidence "$synthetic_audit" "$synthetic_log" "$synthetic_status"; then
    echo "[FAIL] Release sintetica de percepcion; evidencia: $startup_evidence" >&2
    exit 7
  fi
  echo "[PASS] Release sintetica mock validada (sin ROS, red ni hardware)."
  echo "[TFG] evidencia: $startup_evidence"
  exit 0
fi

select_manifest_candidate() {
  python3 - "$1" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path

manifest = Path(sys.argv[1]).expanduser().resolve()
try:
    payload = json.loads(manifest.read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError) as exc:
    raise SystemExit(f"Manifiesto YOLO26 invalido: {manifest}: {exc}")
if payload.get("schema") != "tfg.yolo26.deployment-manifest.v1":
    raise SystemExit(f"Schema de manifiesto YOLO26 no valido: {manifest}")
if payload.get("accepted") is not True:
    raise SystemExit(f"El manifiesto YOLO26 no esta aceptado: {manifest}")
artifacts = payload.get("artifacts")
record = artifacts.get("pytorch") if isinstance(artifacts, dict) else None
filename = record.get("filename") if isinstance(record, dict) else None
if not isinstance(filename, str) or not filename or Path(filename).name != filename:
    raise SystemExit("El manifiesto no declara un artefacto PyTorch local seguro")
candidate = (manifest.parent / filename).resolve()
if candidate.parent != manifest.parent or not candidate.is_file():
    raise SystemExit(f"Candidato YOLO26 final no encontrado: {candidate}")
print(candidate)
PY
}

if [[ -z "$manifest" ]]; then
  if [[ -z "$weights" && -s "$canonical_manifest" ]]; then
    manifest="$canonical_manifest"
  elif [[ -n "$weights" ]]; then
    manifest="$(dirname "$weights")/deployment_manifest.json"
  else
    manifest="$canonical_manifest"
  fi
fi
if [[ -z "$weights" ]]; then
  if [[ -s "$manifest" ]]; then
    if ! weights="$(select_manifest_candidate "$manifest")"; then
      exit 5
    fi
    echo "[TFG] Candidato YOLO26 final seleccionado: $weights"
  else
    if [[ "$profile" == "HARDWARE_SAFE_LAB" && -s "$prompted_lab_weights" ]]; then
      weights="$prompted_lab_weights"
    else
      weights="$baseline_weights"
    fi
  fi
fi
if [[ -z "$model_profile" ]]; then
  if [[ "$(basename "$weights")" == yoloe-* ]]; then
    model_profile="yoloe26s_lab"
  else
    model_profile="yolo26n"
  fi
fi

normalize_bool() {
  case "${1,,}" in
    true|1|yes) printf 'true\n' ;;
    false|0|no) printf 'false\n' ;;
    *) return 1 ;;
  esac
}

if ! lidar_enabled="$(normalize_bool "$lidar_enabled")"; then
  echo "TFG_PERCEPTION_LIDAR_ENABLED debe ser true o false." >&2
  exit 2
fi
if ! lidar_calibration_validated="$(normalize_bool "$lidar_calibration_validated")"; then
  echo "TFG_PERCEPTION_LIDAR_CALIBRATION_VALIDATED debe ser true o false." >&2
  exit 2
fi
if ! require_annotated="$(normalize_bool "$require_annotated")"; then
  echo "TFG_PERCEPTION_REQUIRE_ANNOTATED debe ser true o false." >&2
  exit 2
fi
if [[ -n "$depth_aligned_to_color" ]] && \
  ! depth_aligned_to_color="$(normalize_bool "$depth_aligned_to_color")"; then
  echo "TFG_PERCEPTION_DEPTH_ALIGNED_TO_COLOR debe ser true o false." >&2
  exit 2
fi
if [[ -n "$camera_source_mode" && ! "$camera_source_mode" =~ ^(co_located|external_rgbd_map)$ ]]; then
  echo "Modo de fuente de camara no valido: $camera_source_mode" >&2
  exit 2
fi
if [[ "$camera_source_mode" == "external_rgbd_map" && "$lidar_enabled" == "true" ]]; then
  echo "La camara externa RGB-D no puede asociar bbox con LaserScan Go2." >&2
  exit 2
fi
if [[ "$camera_source_mode" == "external_rgbd_map" ]] && \
  { [[ "$image_topic" == "/frontvideostream" ]] || \
    [[ "$image_topic" == /go2/front_camera/* ]] || \
    [[ "$depth_topic" == /go2/front_camera/* ]] || \
    [[ "$camera_info_topic" == /go2/front_camera/* ]] || \
    [[ "${camera_alias,,}" == *go2* ]] || \
    [[ "${camera_alias,,}" == *front_camera* ]]; }; then
  echo "La camara frontal Go2 no puede declararse como vision externa primaria." >&2
  exit 2
fi
if [[ "$profile" == HARDWARE* ]] && \
  { [[ "$image_topic" == "/frontvideostream" ]] || \
    [[ "$image_topic" == /go2/front_camera/* ]]; }; then
  echo "La camara frontal Go2 es solo diagnostica y no puede alimentar YOLO26 en hardware." >&2
  exit 2
fi
if [[ "$camera_source_mode" == "co_located" ]] && \
  { [[ "$image_topic" == /tfg/orbital/* ]] || \
    [[ "$depth_topic" == /tfg/orbital/* ]] || \
    [[ "$camera_info_topic" == /tfg/orbital/* ]]; }; then
  echo "Los topics /tfg/orbital no pueden declararse como camara co-localizada." >&2
  exit 2
fi
if [[ "$lidar_calibration_validated" == "true" && "$lidar_enabled" != "true" ]]; then
  echo "La calibracion LiDAR no puede habilitarse con la fusion desactivada." >&2
  exit 2
fi
if [[ ! "$lidar_camera_to_scan_yaw_deg" =~ ^[-+]?[0-9]+([.][0-9]+)?$ ]]; then
  echo "El yaw camara-LiDAR debe ser un numero en grados." >&2
  exit 2
fi
if [[ ! "$device" =~ ^(auto|cpu|cuda|cuda:[0-9]+|[0-9]+)$ ]]; then
  echo "Dispositivo YOLO26 no valido: $device" >&2
  exit 2
fi

requested_device="$device"

case "$backend" in
  yolo26|mock|fake) ;;
  *)
    echo "Backend de percepcion no soportado: $backend" >&2
    exit 2
    ;;
esac

if [[ "$profile" == HARDWARE* && "$backend" != "yolo26" ]]; then
  echo "En perfiles HARDWARE_* el backend de percepcion debe ser yolo26." >&2
  exit 3
fi

if [[ "$backend" == "yolo26" ]]; then
  if [[ ! -s "$weights" ]]; then
    echo "Pesos YOLO26 no encontrados: $weights" >&2
    echo "Ejecuta: ./scripts/prepare_yolo26_perception.sh" >&2
    exit 4
  fi
  if [[ -x "$venv_dir/bin/python" ]]; then
    site_dir="$("$venv_dir/bin/python" - <<'PY'
import site
print(site.getsitepackages()[0])
PY
)"
    export PYTHONPATH="$site_dir:${PYTHONPATH:-}"
  fi
  runtime_python="python3"
  [[ -x "$venv_dir/bin/python" ]] && runtime_python="$venv_dir/bin/python"

  if [[ "$device" == "auto" ]]; then
    if "$runtime_python" - <<'PY' >/dev/null 2>&1
import torch
raise SystemExit(0 if torch.cuda.is_available() else 1)
PY
    then
      device="0"
    else
      device="cpu"
    fi
  fi
  if [[ "$device" != "cpu" ]] && ! "$runtime_python" - <<'PY' >/dev/null 2>&1
import torch
raise SystemExit(0 if torch.cuda.is_available() else 1)
PY
  then
    echo "Se solicito GPU ($device), pero PyTorch no detecta CUDA en $venv_dir." >&2
    exit 6
  fi
  if [[ "$requested_device" == "auto" && "$device" == "cpu" ]]; then
    echo "[WARN] CUDA no disponible para YOLO26; se usara CPU y readiness medira el FPS real." >&2
  fi
  verification_required="no"
  # Solo los perfiles que pueden mover la base o navegar requieren el manifiesto
  # para poder usar vision. HARDWARE_ARM_LAB es un alias D1 sin actuacion real.
  case "$profile" in
    HARDWARE_MICRO_LAB|HARDWARE_MAPPED_LAB|HARDWARE_FULL_LAB)
      verification_required="yes"
      ;;
  esac
  if [[ -s "$manifest" ]]; then
    verification_python="python3"
    [[ -x "$venv_dir/bin/python" ]] && verification_python="$venv_dir/bin/python"
    "$verification_python" "$repo_root/tools/export_yolo26_lab.py" verify \
      --manifest "$manifest" \
      --weights "$weights" \
      --report "$log_dir/deployment_verification.json"
    echo "[PASS] Bundle YOLO26 aceptado y hash verificado: $weights"
  elif [[ "$verification_required" == "yes" ]]; then
    echo "Falta manifiesto YOLO26 aceptado para $profile: $manifest" >&2
    echo "Generalo con: ./scripts/export_yolo26_perception.sh ..." >&2
    exit 5
  elif [[ "$profile" == HARDWARE_SAFE_LAB ]]; then
    echo "[WARN] YOLO26 sin manifiesto: solo observacion/calibracion read-only." >&2
    echo "[WARN] No habilites micro-movimiento o navegacion con estos pesos." >&2
  elif [[ "$profile" == HARDWARE_ARM_LAB ]]; then
    echo "[WARN] HARDWARE_ARM_LAB es alias historico D1 solo simulado: YOLO26 queda limitado a observacion de base/camara." >&2
    echo "[WARN] La percepcion no habilita ni depende de movimiento D1." >&2
  elif [[ "$profile" == HARDWARE_* ]]; then
    # Fail-closed: cualquier perfil HARDWARE_* no contemplado arriba nunca lanza
    # percepcion con pesos sin verificar (no asumimos que sea de solo lectura).
    echo "Perfil HARDWARE_* sin manifiesto YOLO26 y no marcado read-only: $profile" >&2
    echo "Anade el perfil a la puerta de verificacion o aporta un manifiesto." >&2
    exit 5
  fi
  "$runtime_python" - <<'PY'
try:
    import ultralytics  # noqa: F401
except Exception as exc:
    raise SystemExit(
        "ultralytics no esta disponible para el Python de runtime. "
        "Ejecuta ./scripts/prepare_yolo26_perception.sh"
    ) from exc
PY
  if [[ ! -s "$env_lock" ]]; then
    echo "Lock del entorno YOLO26 no encontrado: $env_lock" >&2
    exit 7
  fi
  mkdir -p "$(dirname "$preload_report")"
  if ! env -u PYTHONPATH PYTHONNOUSERSITE=1 CUDA_VISIBLE_DEVICES= \
    "$runtime_python" "$repo_root/tools/verify_yolo26_prepared_runtime.py" \
      --venv "$venv_dir" \
      --weights "$weights" \
      --lock "$env_lock" \
      --report "$preload_report" \
      --expected-ultralytics "${TFG_YOLO26_EXPECTED_ULTRALYTICS:-8.4.92}" \
      --expected-numpy "${TFG_YOLO26_EXPECTED_NUMPY:-1.26.4}"; then
    echo "El candidato YOLO26 seleccionado no supero la precarga local: $weights" >&2
    exit 7
  fi
  echo "[PASS] Candidato YOLO26 precargado y atestado: $preload_report"
elif [[ "$device" == "auto" ]]; then
  device="cpu"
fi

if [[ "$lidar_enabled" == "true" && "$lidar_calibration_validated" != "true" ]]; then
  echo "[WARN] LiDAR suscrito sin calibracion validada: el inventario seguira siendo 2D." >&2
fi

capture_canonical_topic() {
  local topic="$1"
  local output="$2"
  timeout --foreground --kill-after=1s "$startup_timeout_s" \
    ros2 topic echo --once --full-length --field data \
      "$topic" std_msgs/msg/String >"$output" 2>"${output}.stderr"
}

capture_image_header_topic() {
  local topic="$1"
  local output="$2"
  timeout --foreground --kill-after=1s "$startup_timeout_s" \
    ros2 topic echo --once --field header.frame_id \
      "$topic" sensor_msgs/msg/Image >"$output" 2>"${output}.stderr"
}

write_startup_evidence() {
  local inventory_capture="$1"
  local health_capture="$2"
  local annotated_capture="$3"
  local movement_required="$4"
  local python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
  [[ -x "$python_bin" ]] || python_bin="python3"
  "$python_bin" - \
    "$startup_evidence" "$inventory_capture" "$health_capture" \
    "$profile" "$backend" "$weights" "$manifest" "$preload_report" \
    "$movement_required" "$annotated_capture" "$annotated_output_topic" \
    "$model_profile" "$require_annotated" <<'PY'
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
    profile,
    backend,
    weights_raw,
    manifest_raw,
    preload_raw,
    movement_required_raw,
    annotated_raw,
    annotated_topic,
    model_profile,
    require_annotated_raw,
) = sys.argv[1:]
output = Path(output_raw)
inventory_path = Path(inventory_raw)
health_path = Path(health_raw)
weights = Path(weights_raw)
manifest = Path(manifest_raw)
preload_path = Path(preload_raw)
movement_required = movement_required_raw == "true"
require_annotated = require_annotated_raw == "true"
annotated_path = Path(annotated_raw)
failures: list[str] = []


def sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_ros_string(path: Path, label: str) -> dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        failures.append(f"{label} publication was not captured: {exc}")
        return {}
    if not raw:
        failures.append(f"{label} publication was empty")
        return {}
    raw = raw.removesuffix("---").strip()
    if raw.startswith("data:"):
        raw = raw.partition(":")[2].strip()
    try:
        decoded = ast.literal_eval(raw)
        if isinstance(decoded, str):
            raw = decoded
    except (SyntaxError, ValueError):
        pass
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        failures.append(f"{label} publication is not a JSON String payload: {exc}")
        return {}
    if not isinstance(payload, dict):
        failures.append(f"{label} publication root is not an object")
        return {}
    return payload


inventory = parse_ros_string(inventory_path, "inventory")
health = parse_ros_string(health_path, "health")
if inventory.get("schema") != "tfg.perception.inventory.v1":
    failures.append("inventory schema is not tfg.perception.inventory.v1")
if inventory.get("topic") != "/tfg/perception/detections":
    failures.append("inventory does not attest the canonical topic")
if inventory.get("available") is not True:
    failures.append("inventory is not available")
if health.get("schema") != "tfg.perception.health.v1":
    failures.append("health schema is not tfg.perception.health.v1")
if health.get("profile") != profile:
    failures.append("health profile does not match the requested startup profile")
if health.get("backend") != model_profile:
    failures.append("health backend does not match the requested model profile")
visualization = health.get("visualization")
annotated_healthy = not (
    not isinstance(visualization, dict)
    or visualization.get("annotated_enabled") is not True
    or visualization.get("annotated_topic") != annotated_topic
    or visualization.get("last_error") is not None
)
if require_annotated and not annotated_healthy:
    failures.append("health does not attest a healthy annotated image stream")
try:
    annotated_header = annotated_path.read_text(encoding="utf-8").strip()
except OSError as exc:
    annotated_header = ""
    if require_annotated:
        failures.append(f"annotated image publication was not captured: {exc}")
if require_annotated and not annotated_header:
    failures.append("annotated image publication was empty")
signals = health.get("signals")
if not isinstance(signals, dict) or signals.get("model_loaded") is not True:
    failures.append("health does not attest a loaded perception model")
if not isinstance(signals, dict) or signals.get("detector_alive") is not True:
    failures.append("health does not attest a live detector")
summary = inventory.get("summary")
motion_ready_count = 0
if isinstance(summary, dict):
    raw_motion_ready_count = summary.get("motion_ready_count", 0)
    if isinstance(raw_motion_ready_count, int) and not isinstance(
        raw_motion_ready_count, bool
    ):
        motion_ready_count = raw_motion_ready_count
strict_hardware_ready = (
    health.get("motion_target_ready") is True and motion_ready_count > 0
)
if movement_required:
    if health.get("motion_target_ready") is not True:
        failures.append("motion-capable hardware requires motion_target_ready health")
    if motion_ready_count <= 0:
        failures.append("motion-capable hardware requires a motion-ready inventory")

preload: dict[str, Any] = {}
if backend == "yolo26":
    try:
        loaded_preload = json.loads(preload_path.read_text(encoding="utf-8"))
        if isinstance(loaded_preload, dict):
            preload = loaded_preload
        else:
            failures.append("candidate preload evidence root is not an object")
    except (OSError, json.JSONDecodeError) as exc:
        failures.append(f"candidate preload evidence is missing or invalid: {exc}")
    if preload.get("ok") is not True:
        failures.append("candidate preload did not pass")
    preload_weights = preload.get("weights")
    expected_hash = sha256(weights)
    if not isinstance(preload_weights, dict) or preload_weights.get("sha256") != expected_hash:
        failures.append("candidate preload hash does not match selected weights")

hardware_profile = profile.startswith("HARDWARE")
candidate = {
    "weights": str(weights.expanduser().resolve()),
    "weights_sha256": sha256(weights),
    "manifest": str(manifest.expanduser().resolve()) if manifest_raw else None,
    "preload_report": str(preload_path.expanduser().resolve()),
}
if backend != "yolo26":
    candidate = {
        "weights": None,
        "weights_sha256": None,
        "manifest": None,
        "preload_report": None,
    }
payload = {
    "schema": "tfg.yolo26.startup-readiness.v1",
    "scope": "live_ros_startup",
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "ok": not failures,
    "profile": profile,
    "backend": backend,
    "movement_readiness_required": movement_required,
    "annotated_required": require_annotated,
    "canonical_topics": {
        "inventory": "/tfg/perception/detections",
        "health": "/tfg/perception/health",
        "annotated": annotated_topic,
    },
    "canonical_publication_observed": bool(inventory) and bool(health),
    "annotated_publication_observed": bool(annotated_header),
    "annotated_healthy": annotated_healthy,
    "hardware_readiness_evidence": hardware_profile,
    "hardware_ready": hardware_profile and strict_hardware_ready and not failures,
    "candidate": candidate,
    "inventory": inventory,
    "health": health,
    "failures": failures,
}
output.parent.mkdir(parents=True, exist_ok=True)
temporary = output.with_suffix(output.suffix + ".tmp")
temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
os.replace(temporary, output)
raise SystemExit(0 if payload["ok"] else 1)
PY
}

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

if ! ros2 pkg prefix perception_bridge >/dev/null 2>&1; then
  (
    cd "$repo_root/ros2_ws"
    colcon build --symlink-install --packages-select perception_bridge
  )
  # shellcheck disable=SC1091
  source "$repo_root/scripts/source_ros_env.sh"
fi

args=(
  launch perception_bridge perception_bridge.launch.py
  "config:=$config"
  "deployment_profile:=$profile"
  "backend:=$backend"
  "model:=$model_profile"
  "weights_path:=$weights"
  "device:=$device"
  "scan_topic:=$scan_topic"
  "lidar_enabled:=$lidar_enabled"
  "lidar_calibration_validated:=$lidar_calibration_validated"
  "lidar_camera_to_scan_yaw_deg:=$lidar_camera_to_scan_yaw_deg"
  "annotated_output_topic:=$annotated_output_topic"
  "annotated_enabled:=true"
)
[[ -n "$image_topic" ]] && args+=("image_topic:=$image_topic")
[[ -n "$depth_topic" ]] && args+=("depth_topic:=$depth_topic")
[[ -n "$camera_info_topic" ]] && args+=("camera_info_topic:=$camera_info_topic")
[[ -n "$camera_frame" ]] && args+=("camera_frame:=$camera_frame")
[[ -n "$base_frame" ]] && args+=("base_frame:=$base_frame")
[[ -n "$robot_pose_health_topic" ]] && args+=(
  "robot_pose_health_topic:=$robot_pose_health_topic"
  "robot_pose_max_health_age_s:=$robot_pose_max_health_age_s"
  "robot_pose_require_health:=true"
)
[[ -n "$camera_source_mode" ]] && args+=("camera_source_mode:=$camera_source_mode")
[[ -n "$camera_alias" ]] && args+=("camera_alias:=$camera_alias")
[[ -n "$camera_map_revision" ]] && args+=("camera_map_revision:=$camera_map_revision")
[[ -n "$calibration_manifest" ]] && args+=("calibration_manifest:=$calibration_manifest")
[[ -n "$depth_aligned_to_color" ]] && args+=("depth_aligned_to_color:=$depth_aligned_to_color")

log_file="$log_dir/yolo26_perception.log"
# Un grupo de sesion propio permite cerrar launch y todos sus nodos hijos si la
# evidencia de readiness falla; evita procesos YOLO huerfanos y VRAM retenida.
nohup setsid ros2 "${args[@]}" >"$log_file" 2>&1 &
pid="$!"

cleanup_failed_startup() {
  if kill -0 "$pid" >/dev/null 2>&1; then
    process_group="$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d ' ' || true)"
    if [[ "$process_group" == "$pid" ]]; then
      kill -TERM -- "-$process_group" >/dev/null 2>&1 || true
      cleanup_deadline=$((SECONDS + 5))
      while kill -0 -- "-$process_group" >/dev/null 2>&1 && \
        (( SECONDS < cleanup_deadline )); do
        sleep 0.1
      done
      if kill -0 -- "-$process_group" >/dev/null 2>&1; then
        kill -KILL -- "-$process_group" >/dev/null 2>&1 || true
      fi
    else
      kill -TERM "$pid" >/dev/null 2>&1 || true
    fi
    wait "$pid" >/dev/null 2>&1 || true
  fi
}

inventory_capture="$log_dir/startup_inventory.txt"
health_capture="$log_dir/startup_health.txt"
annotated_capture="$log_dir/startup_annotated_frame.txt"
inventory_captured="yes"
health_captured="yes"
annotated_captured="yes"
if ! capture_canonical_topic "/tfg/perception/detections" "$inventory_capture"; then
  inventory_captured="no"
fi
if ! capture_canonical_topic "/tfg/perception/health" "$health_capture"; then
  health_captured="no"
fi
if ! capture_image_header_topic "$annotated_output_topic" "$annotated_capture"; then
  annotated_captured="no"
fi

movement_required="false"
case "$profile" in
  HARDWARE_MICRO_LAB|HARDWARE_MAPPED_LAB|HARDWARE_FULL_LAB)
    movement_required="true"
    ;;
esac

evidence_valid="yes"
if ! write_startup_evidence \
  "$inventory_capture" "$health_capture" "$annotated_capture" \
  "$movement_required"; then
  evidence_valid="no"
fi
annotated_gate_failed="no"
if [[ "$require_annotated" == "true" && "$annotated_captured" != "yes" ]]; then
  annotated_gate_failed="yes"
fi
if [[ "$inventory_captured" != "yes" || "$health_captured" != "yes" || \
  "$annotated_gate_failed" == "yes" || \
  "$evidence_valid" != "yes" ]]; then
  cleanup_failed_startup
  echo "[FAIL] Percepcion sin evidencia canonica valida; proceso detenido." >&2
  echo "[TFG] evidencia: $startup_evidence" >&2
  echo "[TFG] log: $log_file" >&2
  exit 8
fi

if ! kill -0 "$pid" >/dev/null 2>&1; then
  echo "[FAIL] perception_bridge termino durante la validacion de readiness." >&2
  echo "[TFG] log: $log_file" >&2
  exit 8
fi
printf 'YOLO26_PERCEPTION_PID=%s\n' "$pid" >>"$pid_file"

echo "[TFG] perception_bridge arrancado (pid=$pid, backend=$backend, profile=$profile, device=$device)"
echo "[TFG] LiDAR: enabled=$lidar_enabled calibrated=$lidar_calibration_validated scan=$scan_topic"
echo "[TFG] evidencia: $startup_evidence"
echo "[TFG] log: $log_file"
