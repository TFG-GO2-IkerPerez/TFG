#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="$repo_root/.venv/bin/python"
host="${VOICE_GATEWAY_HOST:-127.0.0.1}"
port="${VOICE_GATEWAY_PORT:-8040}"
base_url="http://$host:$port"
model_name="${VOICE_GATEWAY_FASTER_WHISPER_MODEL:-tiny}"
tmp_audio="${HOME}/TFG/tmp/faster-whisper-silence.wav"

if [[ ! -x "$python_bin" ]]; then
  echo "Falta la .venv del repo. Ejecuta primero ./scripts/bootstrap_dev.sh" >&2
  exit 1
fi

mkdir -p "$(dirname "$tmp_audio")"
ffmpeg -f lavfi -i anullsrc=r=16000:cl=mono -t 1 -y "$tmp_audio" >/dev/null 2>&1

export PYTHONPATH="$repo_root/tfg_ws/src/intent_parser:$repo_root/tfg_ws/src/safety_supervisor:$repo_root/tfg_ws/src/mock_hw:$repo_root/tfg_ws/src/task_manager:$repo_root/tfg_ws/src/voice_gateway"
export VOICE_GATEWAY_TRANSCRIBER=faster_whisper
export VOICE_GATEWAY_FASTER_WHISPER_MODEL="$model_name"
export VOICE_GATEWAY_FASTER_WHISPER_DEVICE="${VOICE_GATEWAY_FASTER_WHISPER_DEVICE:-cpu}"
export VOICE_GATEWAY_FASTER_WHISPER_COMPUTE_TYPE="${VOICE_GATEWAY_FASTER_WHISPER_COMPUTE_TYPE:-int8}"

cleanup() {
  rm -f "$tmp_audio"
  if [[ -n "${server_pid:-}" ]] && kill -0 "$server_pid" >/dev/null 2>&1; then
    kill "$server_pid" >/dev/null 2>&1 || true
    wait "$server_pid" 2>/dev/null || true
  fi
}
trap cleanup EXIT

"$python_bin" -m uvicorn voice_gateway.app:app --host "$host" --port "$port" >/tmp/tfg_gateway_faster_whisper.log 2>&1 &
server_pid=$!

for _ in {1..90}; do
  if curl -fsS "$base_url/api/health" >/tmp/tfg_gateway_faster_whisper_health.json 2>/dev/null; then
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
echo "Smoke faster-whisper OK en $base_url con modelo $model_name"
