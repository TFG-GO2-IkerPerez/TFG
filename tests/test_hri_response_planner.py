from intent_parser import RuleIntentParser
from voice_gateway.response_planner import DialogueResponsePlanner


def test_response_planner_acknowledges_motion_without_claiming_completion() -> None:
    planner = DialogueResponsePlanner()
    command = RuleIntentParser().parse("robot, ve a la zona segura")

    response = planner.for_command(command).lower()

    assert "de acuerdo" in response
    assert "preparare el movimiento" in response
    assert "candidata" not in response
    assert "boton" not in response
    assert "he llegado" not in response
    assert "complet" not in response


def test_response_planner_unknown_intent_asks_for_clarification() -> None:
    response = DialogueResponsePlanner().for_unknown_intent().lower()

    assert "no he entendido" in response
    assert "contrato seguro" not in response
    assert "mire que hay" in response
    assert "parada" not in response
    assert "abort" not in response


def test_response_planner_hides_internal_safety_reasons() -> None:
    response = (
        DialogueResponsePlanner()
        .for_blocked({"reason": "TFG_NAV2_TF_LOCALIZATION_UNAVAILABLE /cmd_vel"})
        .lower()
    )

    assert "posicion suficientemente fiable" in response
    assert "tfg" not in response
    assert "nav2" not in response
    assert "/cmd_vel" not in response


def test_response_planner_explains_busy_state_naturally() -> None:
    response = (
        DialogueResponsePlanner()
        .for_blocked({"reason": "runtime_busy_action_active"})
        .lower()
    )

    assert "terminando la accion anterior" in response
    assert "runtime" not in response


def test_response_planner_never_echoes_unmapped_internal_reasons() -> None:
    response = (
        DialogueResponsePlanner()
        .for_blocked({"reason": "action_id=go_to_pose slot=goal_frame"})
        .lower()
    )

    assert "action_id" not in response
    assert "slot" not in response
    assert "no esta disponible" in response
