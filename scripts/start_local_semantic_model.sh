#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
quiet="no"
if [[ "${1:-}" == "--quiet" ]]; then
  quiet="yes"
  shift
fi
if [[ $# -gt 0 ]]; then
  echo "Uso: $0 [--quiet]" >&2
  exit 2
fi

# shellcheck disable=SC1091
source "$repo_root/scripts/source_prepared_semantic_env.sh"

endpoint="${VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_ENDPOINT:-}"
model="${VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL:-}"
format="${VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FORMAT:-}"
keep_alive="${VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_KEEP_ALIVE:-30m}"
report="${TFG_SEMANTIC_LOCAL_RUNTIME_REPORT:-$repo_root/var/semantic/local_model_runtime.json}"

if [[ "$format" != "ollama_chat" || -z "$endpoint" || -z "$model" ]]; then
  echo "[FAIL] Falta el contrato local preparado. Ejecuta prepare_local_semantic_model.sh primero." >&2
  exit 2
fi

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

ENDPOINT="$endpoint" MODEL_NAME="$model" KEEP_ALIVE="$keep_alive" REPORT="$report" QUIET="$quiet" \
  "$python_bin" - <<'PY'
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


endpoint = os.environ["ENDPOINT"]
model = os.environ["MODEL_NAME"]
keep_alive_raw = os.environ["KEEP_ALIVE"].strip()
keep_alive: int | str
if re.fullmatch(r"[+-]?\d+", keep_alive_raw):
    # Ollama uses numeric -1 for indefinite residency. Sending the shell value
    # as the JSON string "-1" is parsed as a duration and rejected with HTTP 400.
    keep_alive = int(keep_alive_raw)
else:
    keep_alive = keep_alive_raw
if not endpoint.startswith("http://127.0.0.1:") and not endpoint.startswith("http://localhost:"):
    raise SystemExit("[FAIL] El modelo semantico debe escuchar solo en loopback.")

payload = {
    "model": model,
    "think": False,
    "messages": [
        {"role": "system", "content": "Comprobacion local no ejecutora."},
        {"role": "user", "content": "Responde con el objeto JSON de disponibilidad."},
    ],
    "stream": False,
    "format": {
        "type": "object",
        "properties": {"ready": {"type": "boolean"}},
        "required": ["ready"],
        "additionalProperties": False,
    },
    "options": {"temperature": 0, "top_k": 1, "top_p": 0.1, "seed": 42},
    "keep_alive": keep_alive,
}
request = urllib.request.Request(
    endpoint,
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)
try:
    with urllib.request.urlopen(request, timeout=60.0) as response:
        result = json.loads(response.read().decode("utf-8"))
except urllib.error.HTTPError as exc:
    detail = exc.read().decode("utf-8", errors="replace").strip()[:1000]
    suffix = f": {detail}" if detail else ""
    raise SystemExit(
        f"[FAIL] No se pudo precargar el modelo local: HTTP {exc.code}{suffix}"
    ) from exc
except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
    raise SystemExit(f"[FAIL] No se pudo precargar el modelo local: {exc}") from exc

content = ((result.get("message") or {}).get("content") or "").strip()
try:
    readiness = json.loads(content)
except json.JSONDecodeError as exc:
    raise SystemExit("[FAIL] El modelo local no devolvio JSON de disponibilidad.") from exc
if not isinstance(readiness.get("ready"), bool):
    raise SystemExit(f"[FAIL] Respuesta de disponibilidad inesperada: {readiness}")

ps_endpoint = endpoint.rsplit("/api/chat", 1)[0] + "/api/ps"
with urllib.request.urlopen(ps_endpoint, timeout=5.0) as response:
    running = json.loads(response.read().decode("utf-8"))
models = running.get("models") or []
def model_matches(loaded_name: str, configured_name: str) -> bool:
    if ":" in configured_name:
        return loaded_name == configured_name
    return loaded_name.split(":", 1)[0] == configured_name


if not any(model_matches(str(item.get("name") or ""), model) for item in models):
    raise SystemExit(f"[FAIL] Ollama no mantiene el modelo precargado: {models}")

report = {
    "schema": "tfg.semantic_local_model_runtime.v1",
    "checked_at": datetime.now(timezone.utc).isoformat(),
    "endpoint": endpoint,
    "model": model,
    "keep_alive": keep_alive,
    "ready": True,
    "warmup_response": readiness,
    "running_models": models,
    "execution_boundary": {
        "may_publish_ros": False,
        "may_call_task_manager": False,
        "may_generate_motion_command": False,
    },
}
path = Path(os.environ["REPORT"])
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
if os.environ.get("QUIET") != "yes":
    print(json.dumps(report, sort_keys=True))
PY

if [[ "$quiet" != "yes" ]]; then
  echo "[PASS] Modelo semantico local precargado en loopback: $model"
fi
