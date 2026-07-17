#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_TRANSCRIBER="${VOICE_GATEWAY_TRANSCRIBER:-mock}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="0"
export PYTHONPATH="$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

"$python_bin" - <<'PY'
from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

from tests.asgi_client import ASGISyncClient
from voice_gateway.app import create_app
from voice_gateway.asr import FasterWhisperTranscriber, transcriber_status
from voice_gateway.config import get_settings


def fail(message: str) -> None:
    raise SystemExit(f"[FAIL] {message}")


root = Path(os.environ["TFG_REPO_ROOT"])
smoke_root = Path(os.getenv("TMPDIR", "/tmp")) / "tfg_asr_readiness_smoke"
settings = replace(
    get_settings(),
    transcriber_backend="mock",
    use_ros_orchestrator=False,
    command_log_path=smoke_root / "command_log.jsonl",
    activity_root=smoke_root / "activity",
    diagnostics_root=smoke_root / "diagnostics",
)

client = ASGISyncClient(create_app(settings))
response = client.get("/api/asr/status")
if response.status_code != 200:
    fail(f"/api/asr/status devolvio HTTP {response.status_code}: {response.text}")

payload = response.json()
if payload.get("schema") != "tfg.voice_gateway.asr.status.v1":
    fail(f"schema ASR inesperado: {payload.get('schema')}")
if payload.get("backend") != "mock":
    fail(f"backend ASR inesperado: {payload.get('backend')}")
if payload.get("offline_ready") is not True or payload.get("release_ready") is not True:
    fail(f"mock ASR debe estar listo offline: {payload}")

boundary = payload.get("execution_boundary", {})
if boundary.get("may_publish_ros") or boundary.get("may_call_task_manager"):
    fail(f"ASR no puede actuar sobre ROS/TaskManager: {boundary}")

health = client.get("/api/health").json()
if health.get("asr", {}).get("schema") != "tfg.voice_gateway.asr.status.v1":
    fail("/api/health no adjunta readiness ASR")

contract = client.get("/api/action-contract").json()
if contract.get("asr_status_endpoint") != "/api/asr/status":
    fail(f"contrato no publica asr_status_endpoint: {contract.get('asr_status_endpoint')}")

faster_settings = replace(
    settings,
    transcriber_backend="faster_whisper",
    faster_whisper_model="small",
)
faster_status = transcriber_status(faster_settings)
if faster_status.get("backend") != "faster_whisper":
    fail(f"status faster-whisper inesperado: {faster_status}")
if faster_status.get("requires_network") is not True:
    fail("un identificador de modelo faster-whisper debe marcar riesgo de red/cache")
if faster_status.get("available") is not False:
    fail("faster-whisper con modelo no local no debe estar disponible por defecto")
if faster_status.get("release_ready") is not False:
    fail("faster-whisper con modelo no local no debe pasar release_ready")
if faster_status.get("config", {}).get("model_download_allowed") is not False:
    fail("las descargas de modelo faster-whisper deben estar desactivadas por defecto")
if faster_status.get("config", {}).get("runtime_start_allowed") is not False:
    fail("el runtime no debe arrancar faster-whisper con modelo no local por defecto")
faster_boundary = faster_status.get("execution_boundary", {})
if faster_boundary.get("may_generate_motion_command"):
    fail(f"ASR no puede generar movimiento: {faster_boundary}")
warnings = " ".join(str(item) for item in faster_status.get("warnings", []))
if "bloqueara" not in warnings:
    fail(f"falta warning de bloqueo para faster-whisper: {warnings}")

try:
    FasterWhisperTranscriber(faster_settings)
except RuntimeError as exc:
    if "ruta local" not in str(exc):
        fail(f"bloqueo faster-whisper inesperado: {exc}")
else:
    fail("FasterWhisperTranscriber permitio un modelo no local sin opt-in")

print(
    "[PASS] ASR readiness: mock offline listo; "
    "faster-whisper no-local bloqueado por defecto"
)
PY
