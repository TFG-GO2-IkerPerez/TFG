"""La aproximacion por dialogo a un objeto fisico produce comando EJECUTABLE.

Antes "acercate/ve a la pelota naranja" devolvia candidate=None ("habla pero no
va"). Ahora reusa la frase -> el parser la resuelve a un objetivo visual con coords
reales. El contrato existente de empujar (avance corto) se mantiene intacto.
"""

from __future__ import annotations

import json
from pathlib import Path

from voice_gateway.dialogue_manager import DialogueManager

REPO_ROOT = Path(__file__).resolve().parents[1]
GRAPH_PATH = REPO_ROOT / "config/hri/proactive_assistant_graph.json"


def _manager() -> DialogueManager:
    return DialogueManager(json.loads(GRAPH_PATH.read_text(encoding="utf-8")))


def test_approach_object_yields_executable_candidate() -> None:
    turn = _manager().process_turn(
        "robot, acercate a la pelota naranja", session_id="approach-1"
    )
    assert turn.candidate_command_text == "robot, acercate a la pelota naranja"


def test_go_to_object_yields_candidate() -> None:
    turn = _manager().process_turn("robot, ve a la pelota naranja", session_id="go-1")
    assert turn.candidate_command_text is not None
    assert "pelota naranja" in turn.candidate_command_text


def test_push_object_uses_explicit_interaction_contract() -> None:
    turn = _manager().process_turn(
        "robot, empuja la pelota naranja", session_id="push-1"
    )
    assert turn.candidate_command_text == "robot, empuja la pelota naranja"
