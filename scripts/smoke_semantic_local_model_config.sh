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
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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


class LocalModelHandler(BaseHTTPRequestHandler):
    requests: list[dict[str, Any]] = []

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def do_POST(self) -> None:  # noqa: N802 - stdlib handler API
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8")
        payload = json.loads(body)
        LocalModelHandler.requests.append(
            {
                "path": self.path,
                "body": payload,
                "headers": dict(self.headers),
            }
        )
        candidate = {
            "intent": "take_snapshot",
            "requested_action": "take_snapshot",
            "object": {
                "class": "bottle",
                "color": "green",
                "reference": "nearest",
            },
            "ambiguity": "none",
            "candidate_status": "proposed",
            "confidence": 0.84,
        }
        response = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(candidate),
                    }
                }
            ]
        }
        encoded = json.dumps(response).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


def build_client(
    *,
    backend: str = "cloud_gemini",
    local_endpoint: str = "",
    api_key: str = "",
) -> Client:
    smoke_root = Path("/tmp") / "tfg_semantic_local_model_smoke"
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=smoke_root / backend / "command_log.jsonl",
        activity_root=smoke_root / backend / "activity",
        diagnostics_root=smoke_root / backend / "diagnostics",
        semantic_interpreter_backend=backend,
        semantic_interpreter_timeout_seconds=1.5,
        semantic_interpreter_gemini_api_key=api_key,
        semantic_interpreter_local_endpoint=local_endpoint,
        semantic_interpreter_local_model="semantic-local-smoke",
        semantic_interpreter_local_format="openai_chat",
        semantic_interpreter_local_first_before_cloud=True,
    )
    return Client(create_app(settings))


server = ThreadingHTTPServer(("127.0.0.1", 0), LocalModelHandler)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()

try:
    endpoint = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
    client = build_client(local_endpoint=endpoint)

    schema_payload = client.get("/api/semantic-interpreter-candidate-schema").json()
    provider = schema_payload["provider"]
    if schema_payload["runtime_status"] != "semantic_interpreter_local_model":
        fail(f"schema no anuncia local_model: {schema_payload['runtime_status']}")
    if provider["active_backend"] != "local_model":
        fail(f"provider no prioriza local_model: {provider}")
    if provider["local_model"]["endpoint_is_loopback"] is not True:
        fail(f"endpoint local no se marca como loopback: {provider['local_model']}")
    if provider["cloud"]["api_key_configured"] is not False:
        fail(f"el smoke no debe requerir GEMINI_API_KEY: {provider['cloud']}")

    clear = client.post("/api/semantic-interpret", json={"text": "robot estado"}).json()
    if clear["provider"]["active_backend"] != "rules":
        fail(f"frase clara no debe llamar local_model: {clear['provider']}")
    if LocalModelHandler.requests:
        fail("local_model se llamo para una frase ya resuelta por rules")

    recovered = client.post(
        "/api/semantic-interpret",
        json={"text": "quiero una instantanea de la verdosa"},
    ).json()
    recovered_provider = recovered["provider"]
    if recovered_provider["active_backend"] != "local_model":
        fail(f"frase ambigua no usa local_model: {recovered_provider}")
    if recovered_provider["local_model"]["attempted"] is not True:
        fail(f"provider no marca intento local: {recovered_provider}")
    if recovered_provider["cloud"]["attempted"] is not False:
        fail(f"Gemini no debe intentarse si local_model recupera: {recovered_provider}")
    candidate = recovered["candidate"]
    if candidate["source"] != "local_model":
        fail(f"candidato no se marco local_model: {candidate}")
    if candidate["intent"] != "take_snapshot" or candidate["requested_action"] != "take_snapshot":
        fail(f"candidato local inesperado: {candidate}")
    if candidate["safety"]["may_publish_ros"] or candidate["safety"]["may_call_task_manager"]:
        fail(f"candidato local cruza frontera de ejecucion: {candidate['safety']}")
    if recovered["validation"]["schema_status"] != "ok":
        fail(f"schema local invalido: {recovered['validation']}")

    if len(LocalModelHandler.requests) != 1:
        fail(f"numero de llamadas local inesperado: {len(LocalModelHandler.requests)}")
    request = LocalModelHandler.requests[0]
    if request["path"] != "/v1/chat/completions":
        fail(f"path local inesperado: {request['path']}")
    body = request["body"]
    if body["model"] != "semantic-local-smoke":
        fail(f"modelo local no propagado: {body}")
    response_format = body.get("response_format", {})
    if response_format.get("type") != "json_schema":
        fail(f"response_format local no usa JSON Schema: {body}")
    schema = response_format.get("json_schema", {})
    if schema.get("name") != "semantic_interpreter_candidate":
        fail(f"schema local inesperado: {body}")
    if not isinstance(schema.get("schema"), dict):
        fail(f"schema local no se propaga: {body}")

    blocked = build_client(
        backend="local_model",
        local_endpoint="https://example.com/v1/chat/completions",
    ).post(
        "/api/semantic-interpret",
        json={"text": "ve con la cosa naranja"},
    ).json()
    blocked_provider = blocked["provider"]
    if blocked_provider["active_backend"] != "rules_fallback":
        fail(f"endpoint no loopback no cae a rules_fallback: {blocked_provider}")
    if blocked_provider["local_model"]["endpoint_is_loopback"] is not False:
        fail(f"endpoint externo no se bloqueo: {blocked_provider['local_model']}")
    if "loopback" not in str(blocked_provider["fallback"]).lower():
        fail(f"fallback no explica bloqueo loopback: {blocked_provider}")
finally:
    server.shutdown()
    server.server_close()
    thread.join(timeout=3.0)

print("[PASS] semantic local_model opcional: loopback, rules-first y frontera no ejecutora")
PY
