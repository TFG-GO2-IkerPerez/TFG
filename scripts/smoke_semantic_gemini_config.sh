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

import asyncio
import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
from voice_gateway import semantic_interpreter as semantic_module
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


def build_client(
    *,
    api_key: str = "",
    model: str = "gemini-test",
    timeout_seconds: float = 2.0,
) -> Client:
    root = Path(os.environ["TFG_REPO_ROOT"])
    smoke_root = Path("/tmp") / "tfg_semantic_gemini_config_smoke"
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=smoke_root / "command_log.jsonl",
        activity_root=smoke_root / "activity",
        diagnostics_root=smoke_root / "diagnostics",
        semantic_interpreter_backend="cloud_gemini",
        semantic_interpreter_timeout_seconds=timeout_seconds,
        semantic_interpreter_gemini_api_key=api_key,
        semantic_interpreter_gemini_model=model,
        semantic_interpreter_gemini_models=(model,),
        semantic_interpreter_gemini_endpoint=(
            "https://generativelanguage.googleapis.com/v1beta/interactions"
        ),
    )
    assert root.exists()
    return Client(create_app(settings))


no_key = build_client(api_key="")
schema_payload = no_key.get("/api/semantic-interpreter-candidate-schema").json()
if schema_payload["runtime_status"] != "semantic_interpreter_rules_fallback":
    fail(f"schema no anuncia fallback sin clave: {schema_payload['runtime_status']}")
fallback_payload = no_key.post(
    "/api/semantic-interpret",
    json={"text": "ve con la cosa naranja"},
).json()
provider = fallback_payload["provider"]
if provider["configured_backend"] != "cloud_gemini":
    fail(f"backend configurado inesperado: {provider}")
if provider["active_backend"] != "rules_fallback":
    fail(f"Gemini sin clave no cae a rules: {provider}")
if provider["cloud"]["api_key_configured"] is not False:
    fail(f"Gemini sin clave se marca como configurado: {provider}")
if fallback_payload["candidate"]["source"] != "deterministic_rules":
    fail(f"fallback no usa rules: {fallback_payload['candidate']}")

captured: dict[str, object] = {}


class FakeResponse:
    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        candidate = {
            "intent": "approach_object",
            "requested_action": "approach",
            "object": {
                "class": "ball",
                "color": "orange",
                "reference": "nearest",
            },
            "ambiguity": "none",
            "candidate_status": "proposed",
            "confidence": 0.86,
        }
        return json.dumps({"output_text": json.dumps(candidate)}).encode("utf-8")


def fake_urlopen(request: object, timeout: float) -> FakeResponse:
    captured["timeout"] = timeout
    captured["body"] = json.loads(request.data.decode("utf-8"))
    captured["api_key_header"] = (
        request.get_header("x-goog-api-key")
        or request.get_header("X-goog-api-key")
        or request.get_header("X-Goog-Api-Key")
    )
    return FakeResponse()


semantic_module.urllib.request.urlopen = fake_urlopen
cloud = build_client(api_key="test-key-never-used", model="gemini-test")
cloud_payload = cloud.post(
    "/api/semantic-interpret",
    json={"text": "ve con la cosa naranja"},
).json()
cloud_provider = cloud_payload["provider"]
if cloud_provider["active_backend"] != "cloud_gemini":
    fail(f"backend cloud no activo con clave de prueba: {cloud_provider}")
if cloud_provider["cloud"]["attempted"] is not True:
    fail(f"provider no marca intento cloud: {cloud_provider}")
if captured["api_key_header"] != "test-key-never-used":
    fail("la peticion no incluye x-goog-api-key")
body = captured["body"]
if body["model"] != "gemini-test":
    fail(f"modelo no propagado: {body}")
if body["response_format"]["mime_type"] != "application/json":
    fail(f"response_format no es JSON: {body['response_format']}")
if "schema" not in body["response_format"]:
    fail("no se envio schema al proveedor cloud")
candidate = cloud_payload["candidate"]
if candidate["source"] != "api_model":
    fail(f"candidato cloud no se normalizo como api_model: {candidate}")
if candidate["safety"]["may_publish_ros"] is not False:
    fail(f"candidato cloud intenta publicar ROS: {candidate['safety']}")
if candidate["safety"]["may_call_task_manager"] is not False:
    fail(f"candidato cloud intenta llamar TaskManager: {candidate['safety']}")
if cloud_payload["validation"]["schema_status"] != "ok":
    fail(f"schema cloud invalido: {cloud_payload['validation']}")

print("[PASS] semantic Gemini opcional: fallback sin clave y request schema sin red")
PY
