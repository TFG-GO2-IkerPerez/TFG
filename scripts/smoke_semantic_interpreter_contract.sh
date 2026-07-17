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

"$python_bin" -m json.tool "$repo_root/config/hri/semantic_interpreter_candidate.schema.json" >/dev/null

"$python_bin" - <<'PY'
from __future__ import annotations

import asyncio
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
from voice_gateway.app import create_app
from voice_gateway.config import get_settings


class Client:
    def __init__(self, app: Any) -> None:
        self.app = app

    def get(self, path: str) -> httpx.Response:
        return asyncio.run(self._request("GET", path))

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


def build_client(backend: str = "rules") -> Client:
    root = Path(os.environ["TFG_REPO_ROOT"])
    smoke_root = Path(os.getenv("TMPDIR", "/tmp")) / "tfg_semantic_interpreter_smoke"
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=smoke_root / backend / "command_log.jsonl",
        activity_root=smoke_root / backend / "activity",
        diagnostics_root=smoke_root / backend / "diagnostics",
        semantic_interpreter_backend=backend,
    )
    return Client(create_app(settings))


def assert_valid(payload: dict[str, Any], *, intent: str, action: str) -> None:
    if payload["validation"]["schema_status"] != "ok":
        fail(f"schema invalido: {payload['validation']}")
    execution = payload["execution"]
    if execution != {
        "may_publish_ros": False,
        "may_call_task_manager": False,
        "executed": False,
    }:
        fail(f"execution boundary invalido: {execution}")
    candidate = payload["candidate"]
    if candidate["intent"] != intent:
        fail(f"intent esperado {intent}, recibido {candidate['intent']}")
    if candidate["requested_action"] != action:
        fail(f"accion esperada {action}, recibida {candidate['requested_action']}")
    safety = candidate["safety"]
    if safety["may_publish_ros"] or safety["may_call_task_manager"]:
        fail(f"candidato intento cruzar frontera de ejecucion: {safety}")
    if not safety["must_pass_graph_validation"] or not safety["must_pass_safety_supervisor"]:
        fail(f"candidato no exige validacion posterior: {safety}")
    hint = candidate["reparse_hint"]
    if hint["parser_source"] != "rule_intent_parser":
        fail(f"hint usa parser no permitido: {hint}")
    if action != "none" and not hint["canonical_text"]:
        fail(f"hint no contiene frase canonica para {action}: {hint}")
    if bool(hint["canonical_text"]) != hint["requires_reparse"]:
        fail(f"hint inconsistente: {hint}")


client = build_client("rules")
schema_payload = client.get("/api/semantic-interpreter-candidate-schema").json()
schema = schema_payload["schema"]
if schema_payload["provider"]["active_backend"] != "rules":
    fail("backend rules no esta activo")
if schema["properties"]["safety"]["properties"]["may_publish_ros"]["const"] is not False:
    fail("schema permite publicar ROS")

cases = (
    ("acercate a la pelota naranja", "approach_object", "approach"),
    ("ayuda", "ask_capabilities", "report"),
    ("mira que hay ahi", "scan_environment", "scan"),
    ("empuja la botella verde", "push_object", "push"),
    ("robot estado", "report_status", "report"),
)
for text, intent, action in cases:
    response = client.post("/api/semantic-interpret", json={"text": text})
    if response.status_code != 200:
        fail(f"{text!r} devolvio {response.status_code}: {response.text}")
    assert_valid(response.json(), intent=intent, action=action)

unknown = client.post("/api/semantic-interpret", json={"text": "ponme un cafe"}).json()
candidate = unknown["candidate"]
if candidate["intent"] != "unknown" or candidate["candidate_status"] != "needs_clarification":
    fail(f"desconocido no pide aclaracion: {candidate}")

fallback = build_client("local_model").post(
    "/api/semantic-interpret",
    json={"text": "ve con la cosa naranja"},
).json()
if fallback["provider"]["active_backend"] != "rules_fallback":
    fail(f"backend opcional no cae a rules: {fallback['provider']}")
assert_valid(fallback, intent="unknown", action="none")

print("[PASS] semantic_interpreter contrato rules/fallback validado sin ejecucion ROS")
PY
