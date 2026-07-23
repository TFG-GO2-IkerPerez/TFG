#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

require_key=0
require_cloud=0
for arg in "$@"; do
  case "$arg" in
    --require-key)
      require_key=1
      ;;
    --require-cloud)
      require_key=1
      require_cloud=1
      ;;
    *)
      echo "[FAIL] argumento no reconocido: $arg"
      exit 1
      ;;
  esac
done

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

if [[ -z "${GEMINI_API_KEY:-}" ]]; then
  if [[ "$require_key" == "1" ]]; then
    echo "[FAIL] GEMINI_API_KEY no esta configurada en .env"
    exit 1
  fi
  echo "[SKIP] GEMINI_API_KEY no esta configurada; smoke live Gemini omitido"
  exit 0
fi

export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_TRANSCRIBER="mock"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="0"
export TFG_SEMANTIC_BACKEND="cloud"
export VOICE_GATEWAY_SEMANTIC_INTERPRETER_TIMEOUT_SECONDS="${VOICE_GATEWAY_SEMANTIC_INTERPRETER_TIMEOUT_SECONDS:-6.0}"
export VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODEL="${VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODEL:-gemini-3.1-flash-lite}"
export TFG_GEMINI_LIVE_REQUIRE_CLOUD="$require_cloud"
export PYTHONPATH="$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:$repo_root/tests:${PYTHONPATH:-}"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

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
from voice_gateway.semantic_interpreter import build_semantic_context_snapshot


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


root = Path(os.environ["TFG_REPO_ROOT"])
smoke_root = Path("/tmp") / "tfg_semantic_gemini_live_smoke"
model = os.environ["VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODEL"].strip()
endpoint = os.environ.get("VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_ENDPOINT", "").strip()

settings = replace(
    get_settings(),
    transcriber_backend="mock",
    use_ros_orchestrator=False,
    command_log_path=smoke_root / "command_log.jsonl",
    activity_root=smoke_root / "activity",
    diagnostics_root=smoke_root / "diagnostics",
    activity_recent_limit=5,
    semantic_interpreter_backend="cloud_gemini",
    semantic_interpreter_timeout_seconds=float(
        os.environ.get("VOICE_GATEWAY_SEMANTIC_INTERPRETER_TIMEOUT_SECONDS", "6.0")
    ),
    semantic_interpreter_gemini_api_key=os.environ["GEMINI_API_KEY"].strip(),
    semantic_interpreter_gemini_model=model,
    semantic_interpreter_gemini_models=(model,),
    semantic_interpreter_gemini_endpoint=endpoint,
    semantic_interpreter_local_endpoint="",
    semantic_interpreter_local_first_before_cloud=False,
)
assert root.exists()
app = create_app(settings)
app.state.perception_inventory_store.update(
    {
        "scenario": "semantic_gemini_live_smoke",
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

cases = [("inmortaliza el recipiente esmeralda", {"take_snapshot"}, {"unknown"})]
seen: list[str] = []
for text, expected_cloud_intents, expected_fallback_intents in cases:
    if os.environ.get("TFG_GEMINI_LIVE_REQUIRE_CLOUD") == "1":
        context = build_semantic_context_snapshot(
            graph=app.state.assistant_graph,
            inventory=app.state.perception_inventory_store.snapshot(),
            runtime=app.state.runtime_action_store.snapshot(),
            scan_gate={},
            target_mode="SIMULATION",
            deployment_profile="SIMULATION",
        )
        result = app.state.semantic_interpreter.interpret(
            text,
            schema=app.state.semantic_interpreter_candidate_schema,
            semantic_context=context,
            force_optional_model=True,
        )
        payload = {
            "candidate": result.candidate,
            "validation": result.validation,
            "provider": result.provider,
            "semantic_context": context,
        }
    else:
        response = client.post("/api/semantic-interpret", json={"text": text})
        if response.status_code != 200:
            fail(f"{text!r} devolvio HTTP {response.status_code}")
        payload = response.json()
    provider = payload.get("provider", {})
    candidate = payload.get("candidate", {})
    validation = payload.get("validation", {})
    if validation.get("schema_status") != "ok":
        fail(f"{text!r} incumple schema: {validation}")
    safety = candidate.get("safety", {})
    if safety.get("may_publish_ros") is not False:
        fail(f"{text!r} intenta publicar ROS: {safety}")
    if safety.get("may_call_task_manager") is not False:
        fail(f"{text!r} intenta llamar TaskManager: {safety}")
    intent = str(candidate.get("intent") or "")
    active_backend = str(provider.get("active_backend") or "")
    if active_backend == "cloud_gemini":
        if candidate.get("source") != "api_model":
            fail(f"{text!r} no se normalizo como api_model: {candidate}")
        if intent not in expected_cloud_intents:
            fail(f"{text!r} dio intent cloud inesperado {intent!r}: {candidate}")
        semantic_object = candidate.get("object") or {}
        if semantic_object.get("object_id") != "bottle_green_1":
            fail(f"{text!r} no se limito al inventario validado: {candidate}")
        context = payload.get("semantic_context", {})
        context_object = (context.get("inventory", {}).get("objects") or [{}])[0]
        if any(key in context_object for key in ("x_m", "y_m", "distance_m", "bearing_deg")):
            fail(f"{text!r} expuso geometria en la instantanea: {context_object}")
        seen.append(f"{text!r}->{intent}:cloud")
    elif active_backend == "rules_fallback":
        if os.environ.get("TFG_GEMINI_LIVE_REQUIRE_CLOUD") == "1":
            fail(f"{text!r} no uso Gemini real: {provider}")
        fallback = str(provider.get("fallback") or "")
        if not any(
            marker in fallback
            for marker in ("HTTP 429", "HTTP 503", "temporarily unavailable", "timed out", "quota", "high demand")
        ):
            fail(f"{text!r} fallback Gemini no clasificado: {provider}")
        if candidate.get("source") != "deterministic_rules":
            fail(f"{text!r} fallback no usa rules: {candidate}")
        if intent not in expected_fallback_intents:
            fail(f"{text!r} dio intent fallback inesperado {intent!r}: {candidate}")
        reason = fallback.replace(os.environ.get("GEMINI_API_KEY", ""), "[redacted]")
        reason = reason[:120].replace("\n", " ")
        seen.append(f"{text!r}->{intent}:rules_fallback({reason})")
    elif active_backend == "rules":
        if os.environ.get("TFG_GEMINI_LIVE_REQUIRE_CLOUD") == "1":
            fail(f"{text!r} no intento Gemini real: {provider}")
        if candidate.get("source") != "deterministic_rules":
            fail(f"{text!r} rules no usa candidato determinista: {candidate}")
        seen.append(f"{text!r}->{intent}:rules")
    else:
        fail(f"{text!r} backend inesperado: {provider}")

print(f"[PASS] Gemini live semantic smoke: model={model} cases={', '.join(seen)}")
PY
