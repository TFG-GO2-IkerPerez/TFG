"""Los mensajes de finalizacion de acciones son ricos, variados y con sugerencia de
continuacion (no la frase sosa y repetida que veia el usuario). Test offline sobre la
tabla a nivel de modulo (no instancia el nodo ROS)."""

from __future__ import annotations

from mock_hw.turtlebot_sim_adapter import ACTION_COMPLETION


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
