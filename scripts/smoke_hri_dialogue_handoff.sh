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

import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.asgi_sync_client import ASGISyncClient as TestClient
from voice_gateway.app import create_app
from voice_gateway.config import get_settings


def build_client(tmp: Path, *, hardware: bool = False) -> TestClient:
    os.environ["TFG_TARGET_MODE"] = "HARDWARE" if hardware else "SIMULATION"
    os.environ["TFG_GO2_REAL_MOTION_ENABLE"] = "0"
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp / "commands.jsonl",
        activity_root=tmp / "activity",
        diagnostics_root=tmp / "diagnostics",
    )
    return TestClient(create_app(settings))


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"[FAIL] {message}")


def post(client: TestClient, endpoint: str, payload: dict[str, object]):
    return client.post(endpoint, json=payload)


with TemporaryDirectory(prefix="tfg-dialogue-handoff-") as raw_tmp:
    root = Path(raw_tmp)
    expected = "robot, empuja la pelota naranja"
    session_id = "smoke-dialogue-sim"
    sim = build_client(root / "sim")

    candidate = post(
        sim,
        "/api/dialogue-turn",
        {"text": expected, "session_id": session_id},
    ).json()
    expect(candidate["candidate_command_text"] == expected, "candidato HRI incorrecto")
    expect(candidate["execution_ready"] is True, "candidato sim no listo")
    expect(candidate["command"]["action"] == "push_object", "la pelota debe mapear a push_object")
    expect(candidate["requires_confirmation"] is True, "push_object debe exigir confirmacion")
    expect("push_object" in candidate.get("object_allowed_actions", []), "affordance push ausente")

    no_confirm = post(
        sim,
        "/api/dialogue-execute",
        {
            "session_id": session_id,
            "expected_command_text": expected,
            "explicit_confirm": False,
        },
    )
    expect(no_confirm.status_code == 409, "handoff acepto ejecucion sin confirmacion")

    execution = post(
        sim,
        "/api/dialogue-execute",
        {
            "session_id": session_id,
            "expected_command_text": expected,
            "explicit_confirm": True,
        },
    )
    expect(execution.status_code == 200, f"handoff sim fallo: {execution.text}")
    execution_payload = execution.json()
    expect(
        execution_payload["execution"]["outcome"]["executed"] is True,
        "runtime sim no ejecuto candidato",
    )
    expect(
        execution_payload["dialogue_state"]["last_candidate_command_text"] is None,
        "candidato no consumido",
    )

    replay = post(
        sim,
        "/api/dialogue-execute",
        {
            "session_id": session_id,
            "expected_command_text": expected,
            "explicit_confirm": True,
        },
    )
    expect(replay.status_code == 409, "handoff permitio replay accidental")
    print("[PASS] SIMULATION ejecuta candidato acotado, exige confirmacion y bloquea replay.")

    hardware = build_client(root / "hardware", hardware=True)
    hardware_session = "smoke-dialogue-hardware"
    blocked = post(
        hardware,
        "/api/dialogue-turn",
        {"text": "robot, avanza 20 centimetros", "session_id": hardware_session},
    ).json()
    expect(blocked["blocked"] is True, "hardware safe no bloqueo micro-movimiento")
    hardware_execution = post(
        hardware,
        "/api/dialogue-execute",
        {
            "session_id": hardware_session,
            "expected_command_text": expected,
            "explicit_confirm": True,
        },
    )
    expect(hardware_execution.status_code == 409, "hardware safe ejecuto movimiento")
    print("[PASS] HARDWARE_SAFE_LAB mantiene movimiento fisico bloqueado.")

print("[PASS] handoff dialogo -> runtime validado sin robot real.")
PY
