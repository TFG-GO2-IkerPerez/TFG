#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="$repo_root/.venv/bin/python"
host="${VOICE_GATEWAY_HOST:-127.0.0.1}"
port="${VOICE_GATEWAY_PORT:-8030}"
base_url="http://$host:$port"
model_path="${VOICE_GATEWAY_VOSK_MODEL_PATH:-$HOME/TFG/downloads/models/vosk/vosk-model-small-es-0.42}"
tmp_audio="${HOME}/TFG/tmp/vosk-silence.wav"

if [[ ! -x "$python_bin" ]]; then
  echo "Falta la .venv del repo. Ejecuta primero ./scripts/bootstrap_dev.sh" >&2
  exit 1
fi

if [[ ! -d "$model_path" ]]; then
  echo "No existe el modelo Vosk esperado en $model_path" >&2
  exit 1
fi

mkdir -p "$(dirname "$tmp_audio")"
ffmpeg -f lavfi -i anullsrc=r=16000:cl=mono -t 1 -y "$tmp_audio" >/dev/null 2>&1

export PYTHONPATH="$repo_root/tfg_ws/src/intent_parser:$repo_root/tfg_ws/src/safety_supervisor:$repo_root/tfg_ws/src/mock_hw:$repo_root/tfg_ws/src/task_manager:$repo_root/tfg_ws/src/voice_gateway"
export VOICE_GATEWAY_TRANSCRIBER=vosk
export VOICE_GATEWAY_VOSK_MODEL_PATH="$model_path"

cleanup() {
  rm -f "$tmp_audio"
  if [[ -n "${server_pid:-}" ]] && kill -0 "$server_pid" >/dev/null 2>&1; then
    kill "$server_pid" >/dev/null 2>&1 || true
    wait "$server_pid" 2>/dev/null || true
  fi
}
trap cleanup EXIT

"$python_bin" -m uvicorn voice_gateway.app:app --host "$host" --port "$port" >/tmp/tfg_gateway_vosk.log 2>&1 &
server_pid=$!

for _ in {1..20}; do
  if curl -fsS "$base_url/api/health" >/tmp/tfg_gateway_vosk_health.json 2>/dev/null; then
    break
  fi
  sleep 1
done

curl -fsS "$base_url/api/health"
echo
curl -fsS \
  -X POST "$base_url/api/audio-command" \
  -F "audio=@$tmp_audio;type=audio/wav" \
  -F "auto_confirm=false"
echo
echo "Smoke Vosk OK en $base_url"
