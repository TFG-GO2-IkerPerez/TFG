"""Los mensajes de finalizacion de acciones son ricos, variados y con sugerencia de
continuacion (no la frase sosa y repetida que veia el usuario). Test offline sobre la
tabla a nivel de modulo (no instancia el nodo ROS)."""

from __future__ import annotations

from mock_hw.turtlebot_sim_adapter import (
    ACTION_COMPLETION,
    GUIDED_ROUTE_PUBLIC,
    action_acceptance_message,
)
from task_manager.phrasebook import LONG_RUNNING_CONFIRMATIONS


PUBLIC_JARGON = {
    "mock",
    "d1",
    "nav2",
    "odometria",
    "grafo",
    "contrato",
    "base real",
}

PUBLIC_TECHNICAL_FRAGMENTS = (
    "control de seguridad",
    "backend",
    "mock",
    "nav2",
    "odometria",
    "pose",
    "safetysupervisor",
    "simulado",
    "topic",
    "360",
)


def test_completion_messages_are_rich_and_distinct() -> None:
    messages = {action: text for action, (text, _s) in ACTION_COMPLETION.items()}
    assert messages, "debe haber mensajes de finalizacion"
    for action, text in messages.items():
        # Informativo (no una frase corta y sosa).
        assert len(text) >= 40, (action, text)
        assert text.strip().endswith("."), action
    # Vocabulario variado: ningun mensaje se repite.
    assert len(set(messages.values())) == len(messages)
    # Cubre las acciones inmediatas + manipulacion (sin acciones mudas).
    assert {
        "take_snapshot",
        "arm_ready",
        "arm_stow",
        "gripper_open",
        "gripper_close",
        "push_object",
        "grasp_object",
        "press_button",
    } <= set(messages)


def test_completion_messages_offer_a_next_step() -> None:
    for action, (_text, suggestions) in ACTION_COMPLETION.items():
        assert suggestions, action


def test_completion_messages_hide_runtime_implementation_details() -> None:
    for action, (text, _suggestions) in ACTION_COMPLETION.items():
        lowered = text.lower()
        assert not PUBLIC_JARGON.intersection(lowered.split()), (action, text)
        assert "base real" not in lowered, (action, text)


def test_acceptance_messages_are_contextual_not_internal_ids() -> None:
    samples = {
        "guided_demo_route": {"route_name": "guided_objects"},
        "continue_guided_route": {},
        "push_object": {"target_name": "ball_orange"},
        "grasp_object": {"target_name": "bottle_green"},
        "press_button": {"target_name": "button_red"},
        "go_to_pose": {"location_name": "safe_zone"},
    }
    for action, params in samples.items():
        text = action_acceptance_message(action, params)
        assert "Orden aceptada" not in text
        assert action not in text
        assert len(text) >= 45, (action, text)


def test_guided_route_public_names_do_not_expose_internal_ids() -> None:
    for route_id, data in GUIDED_ROUTE_PUBLIC.items():
        joined = " ".join(data.values())
        assert route_id not in joined
        assert "recorrido guiado" in joined


def test_all_runtime_speech_stays_user_facing() -> None:
    samples = [text for text, _suggestions in ACTION_COMPLETION.values()]
    samples.extend(LONG_RUNNING_CONFIRMATIONS)
    samples.extend(
        text for route in GUIDED_ROUTE_PUBLIC.values() for text in route.values()
    )
    samples.extend(
        action_acceptance_message(action, parameters)
        for action, parameters in {
            "explore_environment": {},
            "take_snapshot": {},
            "report_status": {},
            "stop": {},
            "emergency_abort_to_safe_zone": {},
            "unknown_action": {},
        }.items()
    )

    for text in samples:
        lowered = text.lower()
        assert not any(term in lowered for term in PUBLIC_TECHNICAL_FRAGMENTS), text

    assert (
        action_acceptance_message("explore_environment", {})
        == "Exploracion real iniciada con inventario orbital."
    )
