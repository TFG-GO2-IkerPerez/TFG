#!/usr/bin/env bash
set -euo pipefail

port="${VOICE_GATEWAY_PORT:-8000}"
base_url="${VOICE_GATEWAY_URL:-http://127.0.0.1:${port}}"

python3 - <<'PY' "$base_url"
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
    print("[PASS] TTS fallback navegador activo.")
elif result.get("backend") == "piper" and not result.get("spoken"):
    print(f"[WARN] Piper configurado pero pendiente: {result.get('reason')}")
else:
    print(f"[WARN] TTS sin audio servidor: {result}")
PY
