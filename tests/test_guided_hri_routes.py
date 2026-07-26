from __future__ import annotations

import json
from pathlib import Path

from mock_hw.action_state import action_state_payload
from mock_hw.sim_catalog import ROUTES, SAFE_ZONE_FALLBACKS
from voice_gateway.dialogue_manager import DialogueManager


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_guided_routes_are_interactive_and_finite() -> None:
    for route_name in ("guided_objects", "guided_capabilities"):
        route = ROUTES[route_name]
        assert len(route) >= 4
        for waypoint in route:
            assert waypoint["label"]
            assert waypoint["guided_prompt"]
            options = waypoint["guided_options"]
            assert 2 <= len(options) <= 4
            assert options[-1]["action"] == "continue_guided_route"
            assert options[-1]["command"] == "siguiente objetivo"


def test_guided_routes_use_safe_transit_between_disconnected_areas() -> None:
    object_route = ROUTES["guided_objects"]
    capabilities_route = ROUTES["guided_capabilities"]

    assert all("transit_via" not in waypoint for waypoint in object_route)
    assert "transit_via" not in capabilities_route[0]
    assert "transit_via" not in capabilities_route[1]
    assert "transit_via" in capabilities_route[2]
    assert "transit_via" not in capabilities_route[3]
    transit = capabilities_route[2]["transit_via"]
    assert transit["zone_type"] == "safe"
    assert transit["x_m"] == SAFE_ZONE_FALLBACKS[0]["x_m"]
    assert transit["y_m"] == SAFE_ZONE_FALLBACKS[0]["y_m"]


def test_guided_object_route_respects_object_affordances() -> None:
    route = {
        str(waypoint["target_name"]): waypoint for waypoint in ROUTES["guided_objects"]
    }
    bottle_actions = {
        option["action"] for option in route["bottle_green"]["guided_options"]
    }
    ball_actions = {
        option["action"] for option in route["ball_orange"]["guided_options"]
    }
    box_actions = {option["action"] for option in route["box_blue"]["guided_options"]}
    button_actions = {
        option["action"] for option in route["button_red"]["guided_options"]
    }

    assert "grasp_object" in bottle_actions
    assert "push_object" not in bottle_actions
    assert "push_object" in ball_actions
    assert "grasp_object" not in ball_actions
    assert {"push_object", "grasp_object"} & box_actions == set()
    assert "press_button" in button_actions


def test_awaiting_choice_releases_normal_commands_and_preserves_priority() -> None:
    payload = action_state_payload(
        action_id="guided-1",
        action="guided_demo_route",
        target="task",
        phase="awaiting_choice",
        message="Objetivo alcanzado.",
        suggested_next_actions=["take_snapshot", "continue_guided_route"],
        extra={
            "guided_route_active": True,
            "guided_route_id": "guided_objects",
            "guided_route_index": 0,
            "guided_route_total": 4,
        },
    )

    assert payload["phase"] == "awaiting_choice"
    assert payload["can_accept_normal_command"] is True
    assert "stop" in payload["allowed_priority_commands"]
    assert payload["suggested_next_actions"] == [
        "take_snapshot",
        "continue_guided_route",
    ]


def test_dialogue_imports_guided_object_context_from_runtime() -> None:
    graph = json.loads(
        (REPO_ROOT / "config/hri/proactive_assistant_graph.json").read_text(
            encoding="utf-8"
        )
    )
    manager = DialogueManager(graph)
    manager.process_turn(
        "inicia la ruta guiada de objetos",
        session_id="guided-runtime",
    )

    snapshot = manager.sync_runtime_state(
        "guided-runtime",
        {
            "available": True,
            "phase": "awaiting_choice",
            "action": "guided_demo_route",
            "message": "He llegado a la botella verde.",
            "extra": {
                "guided_route_active": True,
                "guided_route_id": "guided_objects",
                "guided_route_index": 0,
                "guided_route_total": 4,
                "guided_object_class": "bottle",
                "guided_target_name": "bottle_green",
                "guided_target_label": "Botella verde",
            },
        },
    )

    assert snapshot["formal_state"] == "suggesting_affordances"
    assert snapshot["target_object"] == "bottle"
    assert snapshot["target_descriptor"] == "Botella verde"
    assert snapshot["guided_route"] == {
        "id": "guided_objects",
        "index": 0,
        "total": 4,
    }
    option_ids = {item["id"] for item in snapshot["next_step_options"]}
    assert {"take_snapshot", "grasp_object", "continue_guided_route"} <= option_ids


def test_dialogue_accepts_short_continue_only_during_guided_choice() -> None:
    graph = json.loads(
        (REPO_ROOT / "config/hri/proactive_assistant_graph.json").read_text(
            encoding="utf-8"
        )
    )
    for phrase in ("continua", "sigue", "siguiente", "vamos"):
        manager = DialogueManager(graph)
        session_id = f"guided-short-continue-{phrase}"
        manager.process_turn("inicia la ruta guiada de objetos", session_id=session_id)
        manager.sync_runtime_state(
            session_id,
            {
                "available": True,
                "phase": "awaiting_choice",
                "action": "guided_demo_route",
                "message": "He llegado a la botella verde.",
                "extra": {
                    "guided_route_active": True,
                    "guided_route_id": "guided_objects",
                    "guided_route_index": 0,
                    "guided_route_total": 4,
                    "guided_object_class": "bottle",
                    "guided_target_label": "Botella verde",
                },
            },
        )

        turn = manager.process_turn(phrase, session_id=session_id)
        assert turn.candidate_action == "continue_guided_route"
        assert turn.candidate_command_text == "siguiente objetivo"
        assert turn.command is not None
        assert turn.command["action"].value == "continue_guided_route"
        assert turn.execution_ready is True


def test_guided_capabilities_demo_phrase_is_not_consumed_by_generic_help() -> None:
    graph = json.loads(
        (REPO_ROOT / "config/hri/proactive_assistant_graph.json").read_text(
            encoding="utf-8"
        )
    )
    manager = DialogueManager(graph)

    turn = manager.process_turn(
        "haz la demo guiada de capacidades",
        session_id="guided-capabilities-command",
    )

    assert turn.candidate_action == "guided_demo_route"
    assert turn.command is not None
    assert turn.command["action"].value == "guided_demo_route"
    assert turn.command["parameters"]["route_name"] == "guided_capabilities"
    assert turn.execution_ready is True
    assert turn.blocked is False


def test_dialogue_does_not_continue_guided_route_from_short_word_without_context() -> (
    None
):
    graph = json.loads(
        (REPO_ROOT / "config/hri/proactive_assistant_graph.json").read_text(
            encoding="utf-8"
        )
    )
    manager = DialogueManager(graph)

    turn = manager.process_turn("sigue", session_id="guided-short-no-context")

    assert turn.candidate_action is None
    assert turn.command is None
    assert turn.graph_node == "unknown_intent"
    assert turn.blocked is False
    assert turn.semantic_frame["intent_type"] == "unknown_intent"
