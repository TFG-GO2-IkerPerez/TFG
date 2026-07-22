from __future__ import annotations

import json
from pathlib import Path

from voice_gateway.dialogue_manager import DialogueManager


REPO_ROOT = Path(__file__).resolve().parents[1]
GRAPH_PATH = REPO_ROOT / "config/hri/proactive_assistant_graph.json"
PUBLIC_JARGON = (
    "tfg",
    "ros",
    "grafo",
    "contrato",
    "mock",
    "d1",
    "nav2",
    "cola",
    "action id",
)


def _manager() -> DialogueManager:
    return DialogueManager(json.loads(GRAPH_PATH.read_text(encoding="utf-8")))


def test_public_conversation_uses_plain_language_and_keeps_stop_available() -> None:
    manager = _manager()
    turns = (
        manager.process_turn("hola", session_id="public-greeting"),
        manager.process_turn("que puedes hacer", session_id="public-help"),
        manager.process_turn("quiero probar la demo", session_id="public-demo"),
        manager.process_turn("haz un barrido", session_id="public-scan"),
    )

    for turn in turns:
        text = turn.spoken_response.lower()
        assert not any(term in text for term in PUBLIC_JARGON), text
        assert "confirm" not in text, text
        assert "boton de ejecucion" not in text, text

    greeting, help_turn, demo, scan = turns
    assert greeting.suggested_replies == [
        "que puedes hacer",
        "recomiendame una tarea",
        "robot para",
    ]
    assert "'para'" in help_turn.spoken_response.lower()
    assert "parada" in demo.spoken_response.lower()
    assert "parada" in scan.spoken_response.lower()


def test_bare_approach_request_asks_for_a_target_without_moving() -> None:
    turn = _manager().process_turn("acercate", session_id="bare-approach")

    assert turn.blocked is True
    assert turn.command is None
    assert turn.candidate_action == "approach"
    assert "objeto" in turn.spoken_response.lower()
    assert "zona" in turn.spoken_response.lower()


def test_missing_object_uses_a_public_name_and_offers_a_safe_next_step() -> None:
    manager = DialogueManager(
        json.loads(GRAPH_PATH.read_text(encoding="utf-8")),
        perception_inventory_provider=lambda: {
            "available": True,
            "semantic_available": True,
            "detections": [
                {
                    "object_id": "ball_orange_17",
                    "object_class": "ball",
                    "color": "orange",
                    "validated": True,
                }
            ],
        },
    )

    turn = manager.process_turn(
        "busca la pelota azul", session_id="public-missing-object"
    )

    assert turn.blocked is True
    assert turn.command is None
    assert "no veo la pelota azul" in turn.spoken_response.lower()
    assert "ball_orange_17" not in turn.spoken_response
    assert "foto" in turn.spoken_response.lower()


def test_inventory_capabilities_and_stop_always_return_actionable_speech() -> None:
    manager = DialogueManager(
        json.loads(GRAPH_PATH.read_text(encoding="utf-8")),
        perception_inventory_provider=lambda: {
            "available": True,
            "semantic_available": True,
            "detections": [],
        },
    )

    inventory = manager.process_turn("que objetos ves", session_id="public-inventory")
    capabilities = manager.process_turn(
        "que puedes hacer", session_id="public-capabilities"
    )
    stop = manager.process_turn("robot para", session_id="public-stop")

    for turn in (inventory, capabilities, stop):
        assert turn.spoken_response.strip()
        assert not any(term in turn.spoken_response.lower() for term in PUBLIC_JARGON)

    assert "no distingo objetos" in inventory.spoken_response.lower()
    assert "mire alrededor" in inventory.spoken_response.lower()
    assert "estado" not in inventory.spoken_response.lower()
    assert "foto" in capabilities.spoken_response.lower()
    assert "he pedido la parada" in stop.spoken_response.lower()
    assert "confirmare" in stop.spoken_response.lower()
    assert "he cancelado la tarea de detenerme" not in stop.spoken_response.lower()
    assert "queda detenido" not in stop.spoken_response.lower()


def test_execution_stays_in_progress_until_ros_reports_completed() -> None:
    manager = _manager()
    candidate = manager.process_turn(
        "robot, saca una foto", session_id="public-completion"
    )
    assert candidate.candidate_command_text

    executing = manager.record_execution(
        session_id="public-completion",
        expected_command_text=candidate.candidate_command_text,
        outcome={"accepted": True, "executed": True},
        command_action="take_snapshot",
    )
    assert executing["graph_node"] == "navigating"
    assert executing["last_outcome"] == "executing"

    completed = manager.sync_runtime_state(
        "public-completion",
        {
            "available": True,
            "action": "take_snapshot",
            "phase": "completed",
        },
    )
    assert completed["graph_node"] == "task_complete"
    assert completed["last_outcome"] == "completed"
