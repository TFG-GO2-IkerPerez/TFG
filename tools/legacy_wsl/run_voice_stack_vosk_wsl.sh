#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
default_model_path="${HOME}/TFG/downloads/models/vosk/vosk-model-small-es-0.42"

export VOICE_GATEWAY_TRANSCRIBER=vosk
export VOICE_GATEWAY_VOSK_MODEL_PATH="${VOICE_GATEWAY_VOSK_MODEL_PATH:-$default_model_path}"

bash "$repo_root/scripts/run_voice_stack_ros_wsl.sh"
