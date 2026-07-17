#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

export TFG_REPO_ROOT="$repo_root"
export TFG_TARGET_MODE="HARDWARE"
export TFG_GO2_REAL_MOTION_ENABLE="0"
export VOICE_GATEWAY_TRANSCRIBER="${VOICE_GATEWAY_TRANSCRIBER:-mock}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="0"
export PYTHONPATH="$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

"$python_bin" - <<'PY'
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from tools.asgi_sync_client import ASGISyncClient as TestClient
from voice_gateway.app import create_app
from voice_gateway.config import get_settings


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"[FAIL] {message}")


settings = replace(
    get_settings(),
    transcriber_backend="mock",
    use_ros_orchestrator=False,
    command_log_path=Path("var/go2_lab_safe/cheatsheet_command_log.jsonl"),
    activity_root=Path("var/go2_lab_safe/cheatsheet_activity"),
    diagnostics_root=Path("var/go2_lab_safe/cheatsheet_diagnostics"),
    activity_recent_limit=8,
)
client = TestClient(create_app(settings))

cheatsheet = client.get("/api/lab-voice-cheatsheet").json()
expect(
    cheatsheet["current"]["deployment_profile"] == "HARDWARE_SAFE_LAB",
    "el cheatsheet debe auditarse en HARDWARE_SAFE_LAB",
)


def preview(text: str) -> dict[str, object]:
    response = client.post(
        "/api/preview-command",
        json={"text": text, "source": "smoke_lab_voice_cheatsheet"},
    )
    expect(response.status_code == 200, f"preview fallo para {text!r}")
    payload = response.json()
    action = payload.get("command", {}).get("action")
    expect(action and action != "unknown", f"frase no reconocida: {text!r}: {payload}")
    return payload


safe_allowed_keywords = ("estado", "foto", "camara", "para")
for item in cheatsheet["hardware_safe_now"]:
    text = item["phrase"]
    payload = preview(text)
    if any(keyword in text for keyword in safe_allowed_keywords):
        expect(payload["safety"]["allowed"] is True, f"frase segura bloqueada: {text}")

for section in ("hardware_recognized_but_blocked", "simulation_only"):
    for item in cheatsheet[section]:
        text = item["phrase"]
        payload = preview(text)
        expect(
            payload["safety"]["allowed"] is False,
            f"frase {section} no queda bloqueada en hardware seguro: {text}",
        )

dialogue_expectations = {
    "robot, empuja la pelota": "candidate",
    "robot, empuja la botella": "blocked",
    "robot, inspecciona el cono naranja": "recognized",
}
for item in cheatsheet["object_dialogue"]:
    text = item["phrase"]
    response = client.post(
        "/api/dialogue-turn",
        json={"text": text, "session_id": f"cheatsheet-{text}"},
    )
    expect(response.status_code == 200, f"dialogue-turn fallo para {text!r}")
    payload = response.json()
    expected = dialogue_expectations[text]
    if expected == "blocked":
        expect(payload["blocked"] is True, f"debia bloquearse: {text}")
    elif expected == "candidate":
        expect(
            payload.get("candidate_action") or payload.get("candidate_command_text"),
            f"debia producir candidato seguro: {text}",
        )
    else:
        expect(payload.get("object_class"), f"debia reconocer objeto: {text}")

print("[PASS] cheatsheet laboratorio: frases seguras, bloqueadas y simulacion-only validadas")
PY
