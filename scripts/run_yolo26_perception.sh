#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
profile="${TFG_TARGET_MODE:-HARDWARE_SAFE_LAB}"
backend="${TFG_PERCEPTION_BACKEND:-yolo26}"
weights="${TFG_YOLO26_WEIGHTS:-$repo_root/.deps/perception/yolo26n.pt}"
manifest="${TFG_YOLO26_DEPLOYMENT_MANIFEST:-$(dirname "$weights")/deployment_manifest.json}"
config="$repo_root/config/perception/yolo26.yaml"
log_dir="${TFG_PERCEPTION_LOG_DIR:-$repo_root/var/perception}"
pid_file="${TFG_PERCEPTION_PID_FILE:-$log_dir/pids.env}"
venv_dir="${TFG_YOLO26_VENV:-$repo_root/.deps/perception-venv}"
image_topic="${TFG_PERCEPTION_IMAGE_TOPIC:-}"
depth_topic="${TFG_PERCEPTION_DEPTH_TOPIC:-}"
camera_info_topic="${TFG_PERCEPTION_CAMERA_INFO_TOPIC:-}"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/run_yolo26_perception.sh [opciones]

Opciones:
  --profile HARDWARE_SAFE_LAB|HARDWARE_MICRO_LAB|HARDWARE_MAPPED_LAB|HARDWARE_FULL_LAB|SIMULATION
  --backend yolo26|mock
  --weights RUTA
  --manifest RUTA
  --config RUTA
  --log-dir RUTA
  --pid-file RUTA
  --image-topic TOPIC
  --depth-topic TOPIC
  --camera-info-topic TOPIC

Regla:
  En perfiles HARDWARE_* el backend mock esta prohibido y yolo26 requiere pesos locales.
  HARDWARE_MICRO/MAPPED/FULL exige ademas un manifiesto de despliegue aceptado.
  HARDWARE_SAFE_LAB puede usar pesos sin manifiesto solo para observacion read-only.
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

mkdir -p "$log_dir" "$(dirname "$pid_file")"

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
  verification_required="no"
  # Todo perfil HARDWARE_* que permite movimiento (locomocion, navegacion o brazo)
  # y depende de vision exige manifiesto con hash verificado. HARDWARE_ARM_LAB
  # mueve el brazo D1 real y es vision-dependiente, asi que va en la lista.
  case "$profile" in
    HARDWARE_MICRO_LAB|HARDWARE_MAPPED_LAB|HARDWARE_ARM_LAB|HARDWARE_FULL_LAB)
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
  elif [[ "$profile" == HARDWARE_* ]]; then
    # Fail-closed: cualquier perfil HARDWARE_* no contemplado arriba nunca lanza
    # percepcion con pesos sin verificar (no asumimos que sea de solo lectura).
    echo "Perfil HARDWARE_* sin manifiesto YOLO26 y no marcado read-only: $profile" >&2
    echo "Anade el perfil a la puerta de verificacion o aporta un manifiesto." >&2
    exit 5
  fi
  python3 - <<'PY'
try:
    import ultralytics  # noqa: F401
except Exception as exc:
    raise SystemExit(
        "ultralytics no esta disponible para el Python de runtime. "
        "Ejecuta ./scripts/prepare_yolo26_perception.sh"
    ) from exc
PY
fi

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
  "weights_path:=$weights"
)
[[ -n "$image_topic" ]] && args+=("image_topic:=$image_topic")
[[ -n "$depth_topic" ]] && args+=("depth_topic:=$depth_topic")
[[ -n "$camera_info_topic" ]] && args+=("camera_info_topic:=$camera_info_topic")

log_file="$log_dir/yolo26_perception.log"
nohup ros2 "${args[@]}" >"$log_file" 2>&1 &
pid="$!"
printf 'YOLO26_PERCEPTION_PID=%s\n' "$pid" >>"$pid_file"

echo "[TFG] perception_bridge arrancado (pid=$pid, backend=$backend, profile=$profile)"
echo "[TFG] log: $log_file"
