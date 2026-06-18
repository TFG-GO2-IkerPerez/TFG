from __future__ import annotations

import json
from pathlib import Path

from mock_hw.action_state import action_state_payload
from mock_hw.sim_catalog import ROUTES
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

    assert "transit_via" not in object_route[0]
    assert all(waypoint.get("transit_via") for waypoint in object_route[1:])
    assert "transit_via" not in capabilities_route[0]
    assert all(
        waypoint.get("transit_via") for waypoint in capabilities_route[1:-1]
    )
    for waypoint in (*object_route[1:], *capabilities_route[1:-1]):
        transit = waypoint["transit_via"]
        assert transit["zone_type"] == "safe"
        assert transit["x_m"] == -2.0
        assert transit["y_m"] == -0.5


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
