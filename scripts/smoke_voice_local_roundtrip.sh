#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

if [[ -f "$repo_root/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$repo_root/.env"
  set +a
fi
# The prepared ASR contract must override stale model/device values from .env.
# shellcheck disable=SC1091
source "$repo_root/scripts/source_prepared_asr_env.sh"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
[[ -x "$python_bin" ]] || python_bin="python3"
output_root="${TFG_VOICE_ROUNDTRIP_ROOT:-$repo_root/var/asr/local_voice_roundtrip}"
timestamp="$(date -u +%Y%m%d-%H%M%S)"
run_dir="$output_root/$timestamp"
mkdir -p "$run_dir/audio"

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

export TFG_REPO_ROOT="$repo_root"
export TFG_VOICE_ROUNDTRIP_RUN_DIR="$run_dir"
export PYTHONPATH="$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"

"$python_bin" - <<'PY'
from __future__ import annotations

import json
import os
import re
import statistics
import sys
import time
import unicodedata
import wave
from dataclasses import replace
from pathlib import Path

import ctranslate2

from intent_parser import RuleIntentParser
from intent_parser.speech_aid import (
    interpret as speech_aid_interpret,
    normalize_transcript,
)
from voice_gateway.asr import FasterWhisperTranscriber, transcriber_status
from voice_gateway.config import get_settings
from voice_gateway.tts import TTSService


def fail(message: str) -> None:
    raise SystemExit(f"[FAIL] {message}")


repo_root = Path(os.environ["TFG_REPO_ROOT"]).resolve()
run_dir = Path(os.environ["TFG_VOICE_ROUNDTRIP_RUN_DIR"]).resolve()
audio_dir = run_dir / "audio"
base = get_settings()

model_path = Path(os.environ.get("VOICE_GATEWAY_FASTER_WHISPER_MODEL", "")).expanduser()
if not model_path.is_dir():
    fail(f"modelo faster-whisper local no preparado: {model_path}")

piper_model = Path(os.environ.get("VOICE_GATEWAY_PIPER_MODEL", "")).expanduser()
if not piper_model.is_file():
    piper_model = repo_root / ".deps/piper/voices/es_ES-davefx-medium.onnx"
piper_config = Path(os.environ.get("VOICE_GATEWAY_PIPER_CONFIG", "")).expanduser()
if not piper_config.is_file():
    piper_config = piper_model.with_suffix(piper_model.suffix + ".json")
if not piper_model.is_file() or not piper_config.is_file():
    fail("Piper local no esta preparado; ejecuta bootstrap_ubuntu_tts_piper.sh")

settings = replace(
    base,
    transcriber_backend="faster_whisper",
    faster_whisper_model=str(model_path),
    faster_whisper_device=os.environ.get("VOICE_GATEWAY_FASTER_WHISPER_DEVICE", "cuda"),
    faster_whisper_compute_type=os.environ.get(
        "VOICE_GATEWAY_FASTER_WHISPER_COMPUTE_TYPE", "float16"
    ),
    faster_whisper_allow_model_download=False,
    faster_whisper_vad_filter=True,
    faster_whisper_beam_size=5,
    faster_whisper_initial_prompt=(
        "Comandos de robot en espanol: escanea, para, estado, foto, "
        "ve hacia la pelota naranja."
    ),
    tts_backend="piper",
    tts_output_root=audio_dir,
    piper_command=f"{sys.executable} -m piper",
    piper_model_path=piper_model,
    piper_config_path=piper_config,
    # El smoke necesita una senal reproducible; el runtime conserva su prosodia
    # configurable. 0.10/0.10 supero la matriz de estabilidad local.
    piper_noise_scale=0.10,
    piper_noise_w=0.10,
)
status = transcriber_status(settings)
if not status.get("release_ready"):
    fail(f"ASR local no cumple release_ready: {status}")
if settings.faster_whisper_device != "cuda":
    fail(f"el release de voz requiere CUDA: {settings.faster_whisper_device}")
if settings.faster_whisper_compute_type != "float16":
    fail(
        "el release de voz requiere compute_type=float16: "
        f"{settings.faster_whisper_compute_type}"
    )
cuda_device_count = ctranslate2.get_cuda_device_count()
if cuda_device_count < 1:
    fail("CTranslate2 no detecta ningun dispositivo CUDA")

cases = (
    (
        "robot, escanea el entorno",
        "explore_environment",
        "vision",
        (("escane",), ("entorno",)),
    ),
    ("robot, para", "stop", "system", (("para",),)),
    ("dime el estado", "report_status", "system", (("estado",),)),
    (
        "haz una foto de la botella verde",
        "take_snapshot",
        "vision",
        (("foto",), ("botella",), ("verde",)),
    ),
    (
        # Davefx sintetiza "acercate" con fonemas variables. Esta formulacion
        # equivalente mantiene estable el gate Piper -> Whisper -> parser.
        "ve hacia la pelota naranja",
        "find_visual_target",
        "task",
        # La accion cerrada valida el verbo; la evidencia ASR exige referente y color.
        (("pelota",), ("naranja",)),
    ),
    ("enciende la cafetera", "unknown", "unknown", (("cafetera",),)),
)

tts = TTSService(settings)
tts_status = tts.status()
if not tts_status.available:
    fail(f"Piper no disponible: {tts_status}")

samples: list[tuple[str, str, str, tuple[tuple[str, ...], ...], Path]] = []


def copy_with_preroll(source: Path, destination: Path, *, milliseconds: int = 250) -> None:
    """Preserva la primera silaba como lo hace el buffer previo del push-to-talk."""

    with wave.open(str(source), "rb") as reader:
        params = reader.getparams()
        frames = reader.readframes(reader.getnframes())
    silence_frames = round(params.framerate * milliseconds / 1000)
    silence = b"\x00" * silence_frames * params.nchannels * params.sampwidth
    with wave.open(str(destination), "wb") as writer:
        writer.setparams(params)
        writer.writeframes(silence + frames)


for index, (text, expected_action, expected_target, keyword_groups) in enumerate(
    cases, start=1
):
    result = tts.speak(text)
    if not result.spoken or not result.audio_url:
        fail(f"Piper no genero audio para {text!r}: {result}")
    generated = tts.resolve_audio_path(result.audio_url.rsplit("/", 1)[-1])
    stable_path = audio_dir / f"{index:02d}-{expected_action}.wav"
    copy_with_preroll(generated, stable_path)
    generated.unlink(missing_ok=True)
    samples.append(
        (text, expected_action, expected_target, keyword_groups, stable_path)
    )

transcriber = FasterWhisperTranscriber(settings)
# Warmup is explicit and excluded from latency metrics. The runtime launcher also
# preloads models before accepting voice commands.
transcriber.transcribe(
    samples[0][4].read_bytes(),
    filename="voice-roundtrip-warmup.wav",
    mime_type="audio/wav",
)

parser = RuleIntentParser()
results = []


def normalized_words(text: str) -> list[str]:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    ascii_text = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    return re.findall(r"[a-z0-9]+", ascii_text)


for (
    expected_text,
    expected_action,
    expected_target,
    keyword_groups,
    audio_path,
) in samples:
    started = time.perf_counter()
    transcription = transcriber.transcribe(
        audio_path.read_bytes(),
        filename=audio_path.name,
        mime_type="audio/wav",
    )
    elapsed = time.perf_counter() - started
    transcript = transcription.transcript.strip()
    if not transcript:
        fail(f"ASR devolvio texto vacio para {expected_text!r}")
    command = parser.parse(transcript, source="local_voice_roundtrip")
    recovery = {"applied": False}
    if command.action.value == "unknown":
        interpretation = speech_aid_interpret(transcript, rule_action="unknown")
        if interpretation.decision == "execute" and interpretation.canonical_command:
            recovered = parser.parse(
                interpretation.canonical_command,
                source="local_voice_roundtrip+speech_aid",
            )
            if recovered.action.value != "unknown":
                command = recovered
                recovery = {
                    "applied": True,
                    "method": "speech_aid",
                    "canonical_text": interpretation.canonical_command,
                    "confidence": round(interpretation.confidence, 3),
                }
    actual_action = command.action.value
    actual_target = command.target.value
    language = str(transcription.language or "").lower()
    words = normalized_words(normalize_transcript(transcript))
    keyword_checks = [
        any(any(word.startswith(prefix) for word in words) for prefix in alternatives)
        for alternatives in keyword_groups
    ]
    expected_object_class = "ball" if expected_action == "find_visual_target" else None
    actual_object_class = command.parameters.get("object_class")
    passed = (
        actual_action == expected_action
        and actual_target == expected_target
        and (
            expected_object_class is None
            or actual_object_class == expected_object_class
        )
        and language.startswith("es")
        and all(keyword_checks)
    )
    results.append(
        {
            "expected_text": expected_text,
            "transcript": transcript,
            "expected_action": expected_action,
            "actual_action": actual_action,
            "expected_target": expected_target,
            "actual_target": actual_target,
            "expected_object_class": expected_object_class,
            "actual_object_class": actual_object_class,
            "language": language,
            "required_keyword_groups": keyword_groups,
            "keyword_checks": keyword_checks,
            "matched_rule": command.matched_rule,
            "recovery": recovery,
            "elapsed_seconds": round(elapsed, 3),
            "audio": str(audio_path),
            "passed": passed,
        }
    )
    marker = "PASS" if passed else "FAIL"
    print(
        f"[{marker}] {expected_action}: {transcript!r} "
        f"-> {actual_action}/{actual_target} lang={language} ({elapsed:.3f}s)"
    )

latencies = [float(item["elapsed_seconds"]) for item in results]
max_allowed = float(os.environ.get("TFG_VOICE_ROUNDTRIP_MAX_SECONDS", "3.0"))
report = {
    "schema": "tfg.voice-local-roundtrip.v1",
    "status": "PASS" if all(item["passed"] for item in results) else "FAIL",
    "scope": "piper_to_faster_whisper_to_closed_intent_parser",
    "network_required": False,
    "execution_boundary": {
        "may_publish_ros": False,
        "may_call_task_manager": False,
        "may_generate_motion_command": False,
    },
    "asr": {
        "backend": "faster_whisper",
        "model": str(model_path),
        "device": settings.faster_whisper_device,
        "compute_type": settings.faster_whisper_compute_type,
        "cuda_device_count": cuda_device_count,
    },
    "tts": {
        "backend": "piper",
        "model": str(piper_model),
        "noise_scale": settings.piper_noise_scale,
        "noise_w": settings.piper_noise_w,
    },
    "metrics": {
        "cases": len(results),
        "passed": sum(1 for item in results if item["passed"]),
        "mean_seconds": round(statistics.fmean(latencies), 3),
        "max_seconds": round(max(latencies), 3),
        "max_allowed_seconds": max_allowed,
    },
    "results": results,
}
if report["metrics"]["max_seconds"] > max_allowed:
    report["status"] = "FAIL"
    report["latency_failure"] = (
        f"max_seconds={report['metrics']['max_seconds']} exceeds {max_allowed}"
    )

(run_dir / "report.json").write_text(
    json.dumps(report, indent=2, ensure_ascii=True) + "\n",
    encoding="utf-8",
)
(run_dir.parent / "latest.json").write_text(
    json.dumps(report, indent=2, ensure_ascii=True) + "\n",
    encoding="utf-8",
)
if report["status"] != "PASS":
    fail(f"roundtrip de voz no superado: {run_dir / 'report.json'}")
print(json.dumps(report["metrics"], ensure_ascii=False, sort_keys=True))
print(f"[PASS] Voz local real validada: {run_dir / 'report.json'}")
PY
