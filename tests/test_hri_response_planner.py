from intent_parser import RuleIntentParser
from voice_gateway.response_planner import DialogueResponsePlanner


def test_response_planner_marks_motion_as_candidate_not_completion() -> None:
    planner = DialogueResponsePlanner()
    command = RuleIntentParser().parse("robot, ve a la zona segura")

    response = planner.for_command(command).lower()

    assert "accion de movimiento" in response
    assert "candidata" in response
    assert "confirmacion" in response
    assert "he llegado" not in response
    assert "complet" not in response


def test_response_planner_unknown_intent_asks_for_clarification() -> None:
    response = DialogueResponsePlanner().for_unknown_intent().lower()

    assert "no he entendido" in response
    assert "contrato seguro" in response
    assert "escanee" in response
    assert "parada" not in response
    assert "abort" not in response
