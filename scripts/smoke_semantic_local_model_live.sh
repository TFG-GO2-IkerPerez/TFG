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

cleanup() {
  "$repo_root/scripts/stop_local_semantic_model.sh" >/dev/null 2>&1 || true
}
trap cleanup EXIT

"$repo_root/scripts/start_local_semantic_model.sh" --quiet >/dev/null

export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_TRANSCRIBER="mock"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="0"
export PYTHONPATH="$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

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
response = client.post(
    "/api/semantic-interpret",
    json={"text": "toma una postal del recipiente esmeralda"},
)
if response.status_code != 200:
    fail(f"HTTP inesperado: {response.status_code}")
payload = response.json()
provider = payload.get("provider", {})
candidate = payload.get("candidate", {})
validation = payload.get("validation", {})
if provider.get("active_backend") != "local_model":
    fail(f"el fallback local no recupero la frase: {provider}")
if provider.get("cloud", {}).get("attempted"):
    fail(f"Gemini no debe usarse en este smoke: {provider}")
if validation.get("schema_status") != "ok" or validation.get("policy_status") != "ok":
    fail(f"candidato local invalido: {validation}")
if candidate.get("requested_action") != "take_snapshot":
    fail(f"accion local inesperada: {candidate}")
semantic_object = candidate.get("object") or {}
if semantic_object.get("class") != "bottle" or semantic_object.get("color") != "green":
    fail(f"objeto local inesperado: {candidate}")
if semantic_object.get("object_id") != "bottle_green_1":
    fail(f"el modelo no se limito al inventario validado: {candidate}")
context = payload.get("semantic_context", {})
context_object = (context.get("inventory", {}).get("objects") or [{}])[0]
if any(key in context_object for key in ("x_m", "y_m", "distance_m", "bearing_deg")):
    fail(f"la instantanea expuso geometria al modelo: {context_object}")
safety = candidate.get("safety") or {}
if safety.get("may_publish_ros") or safety.get("may_call_task_manager"):
    fail(f"el modelo cruza la frontera no ejecutora: {safety}")
command_response = client.post(
    "/api/text-command",
    json={
        "text": "toma una postal del recipiente esmeralda",
        "auto_confirm": True,
        "source": "semantic_local_live_smoke",
    },
)
if command_response.status_code != 200:
    fail(f"recuperacion local no llego al comando simulado: {command_response.status_code}")
command_payload = command_response.json()
recovery = command_payload.get("semantic_recovery", {})
if not recovery.get("applied") or recovery.get("active_backend") != "local_model":
    fail(f"recuperacion local inesperada: {recovery}")
if command_payload.get("command", {}).get("action") != "take_snapshot":
    fail(f"accion simulada inesperada: {command_payload}")
if command_payload.get("outcome", {}).get("executed") is not True:
    fail(f"el runtime mock no confirmo la accion: {command_payload}")
print(
    "[PASS] semantic local live: "
    f"backend={provider.get('active_backend')} action={candidate.get('requested_action')} "
    "recovery=mock_runtime"
)
PY
