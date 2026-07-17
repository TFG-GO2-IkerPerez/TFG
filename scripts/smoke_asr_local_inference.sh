#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

# shellcheck disable=SC1091
source "$repo_root/scripts/source_prepared_asr_env.sh"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
[[ -x "$python_bin" ]] || python_bin="python3"

cuda_wheel_libs="$($python_bin - <<'PY'
from pathlib import Path

modules = []
for name in ("nvidia.cublas", "nvidia.cudnn"):
    try:
        module = __import__(name, fromlist=["__path__"])
    except ImportError:
        continue
    modules.append(str(Path(module.__path__[0]) / "lib"))
print(":".join(modules))
PY
)"
if [[ -n "$cuda_wheel_libs" ]]; then
  export LD_LIBRARY_PATH="$cuda_wheel_libs${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi

export PYTHONPATH="$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"

"$python_bin" - <<'PY'
from __future__ import annotations

import io
import json
import math
import os
import struct
import time
import wave
from dataclasses import replace
from pathlib import Path

from voice_gateway.asr import FasterWhisperTranscriber, transcriber_status
from voice_gateway.config import get_settings


def fail(message: str) -> None:
    raise SystemExit(f"[FAIL] {message}")


model = Path(os.environ.get("VOICE_GATEWAY_FASTER_WHISPER_MODEL", "")).expanduser()
if not model.is_dir():
    fail(f"modelo faster-whisper local no preparado: {model}")

settings = replace(
    get_settings(),
    transcriber_backend="faster_whisper",
    faster_whisper_model=str(model),
    faster_whisper_device=os.environ.get(
        "VOICE_GATEWAY_FASTER_WHISPER_DEVICE", "cuda"
    ),
    faster_whisper_compute_type=os.environ.get(
        "VOICE_GATEWAY_FASTER_WHISPER_COMPUTE_TYPE", "float16"
    ),
    faster_whisper_allow_model_download=False,
    faster_whisper_vad_filter=False,
    faster_whisper_beam_size=1,
    faster_whisper_initial_prompt="",
)
status = transcriber_status(settings)
if not status.get("release_ready"):
    fail(f"ASR local no cumple release_ready: {status}")

sample_rate = 16000
duration_s = 0.8
buffer = io.BytesIO()
with wave.open(buffer, "wb") as wav_file:
    wav_file.setnchannels(1)
    wav_file.setsampwidth(2)
    wav_file.setframerate(sample_rate)
    frames = (
        struct.pack("<h", int(1200 * math.sin(2 * math.pi * 440 * index / sample_rate)))
        for index in range(int(sample_rate * duration_s))
    )
    wav_file.writeframes(b"".join(frames))

started = time.perf_counter()
transcriber = FasterWhisperTranscriber(settings)
result = transcriber.transcribe(
    buffer.getvalue(),
    filename="asr-gpu-smoke.wav",
    mime_type="audio/wav",
)
elapsed = time.perf_counter() - started
transcriber.settings = replace(settings, faster_whisper_vad_filter=True)
noise_guard = transcriber.transcribe(
    buffer.getvalue(),
    filename="asr-vad-noise-guard.wav",
    mime_type="audio/wav",
)
payload = {
    "schema": "tfg.asr.local_inference_smoke.v1",
    "backend": result.backend,
    "device": settings.faster_whisper_device,
    "compute_type": settings.faster_whisper_compute_type,
    "model": str(model),
    "elapsed_seconds": round(elapsed, 3),
    "transcript": result.transcript,
    "noise_guard_transcript": noise_guard.transcript,
    "network_required": False,
}
if result.backend != "faster_whisper":
    fail(f"backend inesperado: {payload}")
if noise_guard.transcript:
    fail(f"VAD acepto un tono sin voz como comando: {payload}")
print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
print("[PASS] faster-whisper ejecuto inferencia local real")
PY
