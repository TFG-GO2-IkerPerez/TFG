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

"$python_bin" -m json.tool "$repo_root/config/hri/semantic_frame.schema.json" >/dev/null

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

    def get(self, path: str, **kwargs: Any) -> httpx.Response:
        return asyncio.run(self._request("GET", path, **kwargs))

    def post(self, path: str, **kwargs: Any) -> httpx.Response:
        return asyncio.run(self._request("POST", path, **kwargs))

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=True)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            return await client.request(method, path, **kwargs)


def build_client(profile: str) -> Client:
    os.environ["TFG_TARGET_MODE"] = "HARDWARE" if profile == "hardware" else "SIMULATION"
    os.environ["TFG_GO2_REAL_MOTION_ENABLE"] = "0"
    root = Path(os.environ["TFG_REPO_ROOT"])
    smoke_root = Path(os.getenv("TMPDIR", "/tmp")) / "tfg_semantic_schema_smoke"
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=smoke_root / profile / "command_log.jsonl",
        activity_root=smoke_root / profile / "activity",
        diagnostics_root=smoke_root / profile / "diagnostics",
    )
    return Client(create_app(settings))


def fail(message: str) -> None:
    raise SystemExit(f"[FAIL] {message}")


def matches_type(value: Any, expected: Any) -> bool:
    allowed = expected if isinstance(expected, list) else [expected]
    checks = {
        "null": lambda item: item is None,
        "string": lambda item: isinstance(item, str),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "number": lambda item: isinstance(item, (int, float)) and not isinstance(item, bool),
        "boolean": lambda item: isinstance(item, bool),
        "object": lambda item: isinstance(item, dict),
    }
    return any(checks[item](value) for item in allowed)


def validate_frame(schema: dict[str, Any], frame: dict[str, Any]) -> None:
    required = set(schema["required"])
    properties = schema["properties"]
    if set(frame) != required:
        fail(f"campos semantic_frame inesperados: {sorted(set(frame) ^ required)}")
    for key, value in frame.items():
        rule = properties[key]
        if "const" in rule and value != rule["const"]:
            fail(f"{key} no respeta const: {value!r}")
        if "enum" in rule and value not in rule["enum"]:
            fail(f"{key} fuera de enum: {value!r}")
        if "type" in rule and not matches_type(value, rule["type"]):
            fail(f"{key} no respeta type {rule['type']}: {value!r}")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in rule and value < rule["minimum"]:
                fail(f"{key} menor que minimum")
            if "maximum" in rule and value > rule["maximum"]:
                fail(f"{key} mayor que maximum")


sim = build_client("simulation")
schema_payload = sim.get("/api/semantic-frame-schema").json()
schema = schema_payload["schema"]
if schema.get("additionalProperties") is not False:
    fail("schema debe bloquear propiedades adicionales")

phrases = (
    "hola robot",
    "robot, empuja la botella verde",
    "robot, empuja la pelota naranja",
    "robot, avanza 20 centimetros",
    "me da miedo, para",
)
for index, phrase in enumerate(phrases):
    frame = sim.post(
        "/api/dialogue-turn",
        json={"text": phrase, "session_id": f"schema-sim-{index}"},
    ).json()["semantic_frame"]
    validate_frame(schema, frame)

hardware = build_client("hardware")
frame = hardware.post(
    "/api/dialogue-turn",
    json={"text": "robot, avanza 20 centimetros", "session_id": "schema-hw"},
).json()["semantic_frame"]
validate_frame(schema, frame)
if frame["profile"] != "HARDWARE_SAFE_LAB":
    fail("hardware seguro no queda reflejado en semantic_frame")
if frame["execution_contract"] != "blocked_by_graph_or_safety":
    fail("hardware seguro no bloquea micro-movimiento")

print("[PASS] semantic_frame validado contra JSON schema estricto en SIMULATION y HARDWARE_SAFE_LAB")
PY
