#!/usr/bin/env bash
set -euo pipefail

port="${VOICE_GATEWAY_PORT:-8000}"
base_url="${VOICE_GATEWAY_URL:-http://127.0.0.1:${port}}"
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

if [[ "${TFG_TTS_SMOKE_OFFLINE:-1}" == "1" ]]; then
  export PYTHONPATH="$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"
  "$python_bin" - <<'PY'
from __future__ import annotations

from dataclasses import replace

from tools.asgi_sync_client import ASGISyncClient as TestClient

from voice_gateway.app import create_app
from voice_gateway.config import get_settings

settings = replace(
    get_settings(),
    transcriber_backend="mock",
    use_ros_orchestrator=False,
)
client = TestClient(create_app(settings))

status = client.get("/api/tts/status")
if status.status_code != 200:
    raise SystemExit(f"[FAIL] HTTP {status.status_code} /api/tts/status: {status.text}")
status_payload = status.json()
if status_payload.get("backend") not in {"browser", "piper", "disabled"}:
    raise SystemExit(f"[FAIL] Backend TTS inesperado: {status_payload}")
print(
    f"[PASS] TTS offline status: {status_payload.get('backend')} "
    f"available={status_payload.get('available')}"
)

result = client.post(
    "/api/tts/speak",
    json={"text": "Sistema de voz del asistente preparado."},
)
if result.status_code != 200:
    raise SystemExit(f"[FAIL] HTTP {result.status_code} /api/tts/speak: {result.text}")
payload = result.json()
if payload.get("backend") == "piper" and payload.get("spoken"):
    if not payload.get("audio_url"):
        raise SystemExit(f"[FAIL] Piper no devolvio audio_url: {payload}")
    print(f"[PASS] Piper genero audio: {payload.get('audio_url')}")
elif payload.get("backend") == "browser":
    if payload.get("spoken"):
        raise SystemExit(f"[FAIL] SpeechSynthesis navegador no debe hablar automaticamente: {payload}")
    print("[PASS] TTS navegador rechazado; no hay fallback automatico.")
elif payload.get("backend") == "piper" and not payload.get("spoken"):
    print(f"[WARN] Piper configurado pero pendiente: {payload.get('reason')}")
else:
    print(f"[WARN] TTS sin audio servidor: {payload}")
PY
  exit 0
fi

"$python_bin" - <<'PY' "$base_url"
import json
import sys
import urllib.error
import urllib.request

base_url = sys.argv[1].rstrip("/")


def request(path: str, payload: dict[str, object] | None = None) -> dict[str, object]:
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base_url + path, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"[FAIL] HTTP {exc.code} {path}: {body}") from exc
    except OSError as exc:
        raise SystemExit(f"[WARN] Gateway no disponible en {base_url}: {exc}") from exc


status = request("/api/tts/status")
if status.get("backend") not in {"browser", "piper", "disabled"}:
    raise SystemExit(f"[FAIL] Backend TTS inesperado: {status}")
print(f"[PASS] TTS status: {status.get('backend')} available={status.get('available')}")

result = request("/api/tts/speak", {"text": "Sistema de voz del asistente preparado."})
if result.get("backend") == "piper" and result.get("spoken"):
    audio_url = result.get("audio_url")
    if not audio_url:
      raise SystemExit(f"[FAIL] Piper no devolvio audio_url: {result}")
    req = urllib.request.Request(base_url + str(audio_url))
    with urllib.request.urlopen(req, timeout=15) as response:
        content_type = response.headers.get("content-type", "")
        sample = response.read(16)
    if not sample or "audio" not in content_type:
        raise SystemExit(f"[FAIL] Audio Piper invalido: {content_type}")
    print(f"[PASS] Piper genero audio: {audio_url}")
elif result.get("backend") == "browser":
    if result.get("spoken"):
      raise SystemExit(f"[FAIL] SpeechSynthesis navegador no debe hablar automaticamente: {result}")
    print("[PASS] TTS navegador rechazado; no hay fallback automatico.")
elif result.get("backend") == "piper" and not result.get("spoken"):
    print(f"[WARN] Piper configurado pero pendiente: {result.get('reason')}")
else:
    print(f"[WARN] TTS sin audio servidor: {result}")
PY
