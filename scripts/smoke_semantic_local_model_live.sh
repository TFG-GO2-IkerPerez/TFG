#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

if [[ "${1:-}" == "--help" ]]; then
  echo "Uso: $0"
  echo "Valida el modelo semantico local ya preparado. No inicia ROS ni Gemini."
  exit 0
fi
if [[ $# -gt 0 ]]; then
  echo "[FAIL] argumento no reconocido: $1" >&2
  exit 2
fi

# shellcheck disable=SC1091
source "$repo_root/scripts/source_prepared_semantic_env.sh"
if [[ "${VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FORMAT:-}" != "ollama_chat" ]]; then
  echo "[SKIP] No hay modelo semantico local preparado."
  exit 0
fi

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

# A launcher-owned model must remain resident after this diagnostic smoke. The
# smoke only unloads a model it had to warm itself.
local_model_was_preloaded=0
if ENDPOINT="${VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_ENDPOINT}" \
  MODEL_NAME="${VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL}" \
  "$python_bin" - <<'PY'
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request


endpoint = os.environ["ENDPOINT"]
model = os.environ["MODEL_NAME"]
ps_endpoint = endpoint.rsplit("/api/chat", 1)[0] + "/api/ps"
try:
    with urllib.request.urlopen(ps_endpoint, timeout=1.0) as response:
        payload = json.loads(response.read().decode("utf-8"))
except (OSError, ValueError, json.JSONDecodeError, urllib.error.URLError):
    raise SystemExit(1)

models = payload.get("models") if isinstance(payload, dict) else []
loaded = any(
    isinstance(item, dict)
    and (
        str(item.get("name") or item.get("model") or "") == model
        or (
            ":" not in model
            and str(item.get("name") or item.get("model") or "")
            == f"{model}:latest"
        )
    )
    for item in models
)
raise SystemExit(0 if loaded else 1)
PY
then
  local_model_was_preloaded=1
fi

cleanup() {
  if [[ "$local_model_was_preloaded" != "1" ]]; then
    "$repo_root/scripts/stop_local_semantic_model.sh" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

"$repo_root/scripts/start_local_semantic_model.sh" --quiet >/dev/null

export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_TRANSCRIBER="mock"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="0"
export PYTHONPATH="$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"

"$python_bin" - <<'PY'
from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from voice_gateway.app import create_app
from voice_gateway.config import get_settings


class Client:
    def __init__(self, app: Any) -> None:
        self.app = app

    def post(self, path: str, *, json: dict[str, Any]) -> httpx.Response:
        return asyncio.run(self._request("POST", path, json=json))

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=True)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            return await client.request(method, path, **kwargs)


def fail(message: str) -> None:
    raise SystemExit(f"[FAIL] {message}")


root = Path("/tmp") / "tfg_semantic_local_model_live_smoke"
settings = replace(
    get_settings(),
    transcriber_backend="mock",
    use_ros_orchestrator=False,
    command_log_path=root / "command_log.jsonl",
    activity_root=root / "activity",
    diagnostics_root=root / "diagnostics",
    semantic_interpreter_backend="cloud_gemini",
    semantic_interpreter_gemini_api_key="",
    semantic_interpreter_timeout_seconds=3.0,
    semantic_interpreter_local_first_before_cloud=True,
)
app = create_app(settings)
app.state.perception_inventory_store.update(
    {
        "scenario": "semantic_local_live_smoke",
        "mode": "localized_3d",
        "source": "semantic_discovery_ground_truth",
        "available": True,
        "detections": [
            {
                "object_id": "ball_orange_1",
                "object_class": "ball",
                "color": "orange",
                "confidence": 0.94,
                "validated": True,
                "localized": True,
                "approach_goal": {"x_m": 0.4, "y_m": -0.8, "yaw_deg": -30.0},
                "distance_m": 1.0,
                "bearing_deg": -18.0,
            },
            {
                "object_id": "bottle_green_1",
                "object_class": "bottle",
                "color": "green",
                "confidence": 0.92,
                "validated": True,
                "localized": True,
                "approach_goal": {"x_m": 1.0, "y_m": 0.2, "yaw_deg": 0.0},
                "distance_m": 1.2,
                "bearing_deg": 8.0,
            }
        ],
    }
)
client = Client(app)

cases = (
    (
        "reduce la separacion respecto al esferico naranja",
        "approach",
        "find_visual_target",
        "ball",
        "orange",
        "ball_orange_1",
    ),
    (
        "empuja suavemente el esferico naranja",
        "push",
        "push_object",
        "ball",
        "orange",
        "ball_orange_1",
    ),
    (
        "retrata el contenedor esmeralda",
        "take_snapshot",
        "take_snapshot",
        "bottle",
        "green",
        "bottle_green_1",
    ),
)

for (
    text,
    expected_action,
    expected_command_action,
    expected_class,
    expected_color,
    expected_id,
) in cases:
    response = client.post("/api/semantic-interpret", json={"text": text})
    if response.status_code != 200:
        fail(f"HTTP inesperado para {text!r}: {response.status_code}")
    payload = response.json()
    provider = payload.get("provider", {})
    candidate = payload.get("candidate", {})
    validation = payload.get("validation", {})
    if provider.get("active_backend") != "local_model":
        fail(f"el fallback local no recupero {text!r}: {provider}")
    if provider.get("cloud", {}).get("attempted"):
        fail(f"Gemini no debe usarse en este smoke: {provider}")
    if validation.get("schema_status") != "ok" or validation.get("policy_status") != "ok":
        fail(f"candidato local invalido para {text!r}: {validation}")
    if candidate.get("requested_action") != expected_action:
        fail(f"accion local inesperada para {text!r}: {candidate}")
    semantic_object = candidate.get("object") or {}
    if (
        semantic_object.get("class") != expected_class
        or semantic_object.get("color") != expected_color
        or semantic_object.get("object_id") != expected_id
    ):
        fail(f"objeto local inesperado para {text!r}: {candidate}")
    context_objects = payload.get("semantic_context", {}).get("inventory", {}).get("objects") or []
    if any(
        key in context_object
        for context_object in context_objects
        for key in ("x_m", "y_m", "distance_m", "bearing_deg")
    ):
        fail(f"la instantanea expuso geometria al modelo: {context_objects}")
    safety = candidate.get("safety") or {}
    if safety.get("may_publish_ros") or safety.get("may_call_task_manager"):
        fail(f"el modelo cruza la frontera no ejecutora: {safety}")

    command_response = client.post(
        "/api/text-command",
        json={
            "text": text,
            "auto_confirm": True,
            "source": "semantic_local_live_smoke",
        },
    )
    if command_response.status_code != 200:
        fail(
            "recuperacion local no llego al comando simulado para "
            f"{text!r}: {command_response.status_code}"
        )
    command_payload = command_response.json()
    recovery = command_payload.get("semantic_recovery", {})
    if not recovery.get("applied") or recovery.get("active_backend") != "local_model":
        fail(f"recuperacion local inesperada para {text!r}: {recovery}")
    if command_payload.get("command", {}).get("action") != expected_command_action:
        fail(f"accion simulada inesperada para {text!r}: {command_payload}")
    if command_payload.get("outcome", {}).get("executed") is not True:
        fail(f"el runtime mock no confirmo {text!r}: {command_payload}")
    print(
        "[PASS] semantic local live: "
        f"backend={provider.get('active_backend')} action={expected_action} "
        f"object={expected_id} recovery=mock_runtime"
    )
PY
