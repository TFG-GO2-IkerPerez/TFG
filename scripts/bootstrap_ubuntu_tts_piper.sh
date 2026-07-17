#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="$repo_root/.venv/bin/python"
voices_dir="$repo_root/.deps/piper/voices"
model_name="${VOICE_GATEWAY_PIPER_VOICE_NAME:-es_ES-davefx-medium}"
if [[ "$model_name" != "es_ES-davefx-medium" ]]; then
  echo "[FAIL] Pre-laboratorio usa una unica voz local fija: es_ES-davefx-medium" >&2
  exit 2
fi
model_file="$voices_dir/${model_name}.onnx"
config_file="$voices_dir/${model_name}.onnx.json"
model_url="${PIPER_MODEL_URL:-https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/davefx/medium/es_ES-davefx-medium.onnx}"
config_url="${PIPER_CONFIG_URL:-https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/davefx/medium/es_ES-davefx-medium.onnx.json}"

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"
prepare_log_dir "$repo_root/var/bootstrap_logs"

ensure_venv() {
  if [[ -x "$python_bin" ]]; then
    pass ".venv lista: $python_bin"
    return 0
  fi
  if ! command -v python3 >/dev/null 2>&1; then
    fail "python3 no esta disponible."
    return 1
  fi
  phase "Creando .venv para TTS local"
  python3 -m venv "$repo_root/.venv"
  pass ".venv creada."
}

download_if_missing() {
  local url="$1"
  local target="$2"
  if [[ -s "$target" ]]; then
    pass "Asset Piper presente: $target"
    return 0
  fi
  if ! command -v curl >/dev/null 2>&1; then
    warn "curl no esta disponible; no puedo descargar $target."
    return 2
  fi
  mkdir -p "$(dirname "$target")"
  phase "Descargando $(basename "$target")"
  if curl -fsSL --retry 3 --connect-timeout 15 "$url" -o "$target"; then
    pass "Descargado: $target"
    return 0
  fi
  rm -f "$target"
  warn "No se pudo descargar $target. TTS quedara no disponible; el control de texto sigue operativo."
  return 2
}

phase "Bootstrap Piper TTS local"
ensure_venv

run_step "pip_piper_tts" "$python_bin" -m pip install -q --upgrade pip setuptools wheel piper-tts
download_if_missing "$model_url" "$model_file" || true
download_if_missing "$config_url" "$config_file" || true

export VOICE_GATEWAY_TTS_BACKEND=piper
export VOICE_GATEWAY_PIPER_COMMAND="$repo_root/.venv/bin/piper"
export VOICE_GATEWAY_PIPER_MODEL="$model_file"
export VOICE_GATEWAY_PIPER_CONFIG="$config_file"

if [[ -s "$model_file" && -s "$config_file" ]]; then
  pass "Piper listo para usar con modelo $model_name."
else
  pending "Piper instalado, pero falta modelo/config. TTS queda no disponible; el control de texto sigue operativo."
fi

cat <<EOF

Variables recomendadas:
  VOICE_GATEWAY_TTS_BACKEND=piper
  VOICE_GATEWAY_PIPER_COMMAND=$repo_root/.venv/bin/piper
  VOICE_GATEWAY_PIPER_MODEL=$model_file
  VOICE_GATEWAY_PIPER_CONFIG=$config_file

Para Docker/release reconstruye la imagen:
  ./scripts/build_docker_stack.sh
EOF

write_summary_files "$repo_root/var/host_audit/latest" "tts_piper_summary"
bootstrap_exit_code
exit $?
