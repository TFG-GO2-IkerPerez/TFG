#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

export PYTHONPATH="$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

"$python_bin" - <<'PY'
from __future__ import annotations

import json
from pathlib import Path

from voice_gateway.dialogue_manager import DialogueManager


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"[FAIL] {message}")


root = Path.cwd()
graph = json.loads((root / "config/hri/proactive_assistant_graph.json").read_text())
now = [100.0]
manager = DialogueManager(
    graph,
    session_idle_timeout_s=5.0,
    max_sessions=2,
    clock=lambda: now[0],
)
candidate = manager.process_turn(
    "robot, empuja la pelota naranja",
    session_id="candidate",
)
expect(candidate.candidate_command_text == "robot, empuja la pelota naranja", "falta candidato")
expect(candidate.command["action"] == "push_object", "candidato de pelota debe ser push_object")
now[0] += 6.0
expect(manager.snapshot("candidate")["turns"] == 0, "candidato antiguo sigue vivo")

manager.process_turn("me da miedo", session_id="locked")
now[0] += 6.0
health = manager.lifecycle_snapshot()
expect(health["active_sessions"] == 1, "la sesion protegida no se conserva")
expect(health["locked_sessions"] == 1, "falta lock conservador")
expect(health["expired_sessions_total"] == 1, "no se registro la caducidad")

print("[PASS] lifecycle HRI: candidatos caducan y locks de seguridad no se purgan automaticamente")
PY
