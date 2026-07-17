from intent_parser import (
    CommandAction,
    CommandTarget,
    HighLevelCommand,
    RuleIntentParser,
)
from voice_gateway.response_planner import DialogueResponsePlanner


def test_response_planner_acknowledges_motion_without_claiming_completion() -> None:
    planner = DialogueResponsePlanner()
    command = RuleIntentParser().parse("robot, ve a la zona segura")

    response = planner.for_command(command).lower()

    assert "movimiento" in response
    assert "antes de continuar" in response
    assert "candidata" not in response
    assert "boton" not in response
    assert "he llegado" not in response
    assert "complet" not in response


def test_response_planner_unknown_intent_asks_for_clarification() -> None:
    response = DialogueResponsePlanner().for_unknown_intent().lower()

    assert "no he entendido" in response
    assert "contrato seguro" not in response
    assert "foto" in response
    assert "estado" in response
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
    assert "pedirme el estado" in response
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
    assert "otra tarea" in response


def test_response_planner_names_objects_from_human_parameters_not_ids() -> None:
    planner = DialogueResponsePlanner()
    commands = (
        (
            CommandAction.PUSH_OBJECT,
            {"object_class": "ball", "color": "blue"},
            "pelota azul",
        ),
        (
            CommandAction.GRASP_OBJECT,
            {"object_class": "bottle", "color": "green"},
            "botella verde",
        ),
        (
            CommandAction.PRESS_BUTTON,
            {"object_class": "button", "color": "red"},
            "boton rojo",
        ),
        (
            CommandAction.GRASP_OBJECT,
            {"object_class": "cup", "color": "red"},
            "taza roja",
        ),
        (
            CommandAction.PUSH_OBJECT,
            {"object_class": "cone", "color": "orange"},
            "cono naranja",
        ),
        (
            CommandAction.GRASP_OBJECT,
            {"object_class": "backpack", "color": "blue"},
            "mochila azul",
        ),
    )

    for action, parameters, expected_object in commands:
        command = HighLevelCommand(
            raw_text="orden de prueba",
            normalized_text="orden de prueba",
            action=action,
            target=CommandTarget.ARM,
            parameters={
                **parameters,
                "object_id": "operator_object_007",
                "target_name": "operator_object_007",
            },
        )

        response = planner.for_command(command).lower()

        assert expected_object in response
        assert "operator_object_007" not in response
        assert "antes de continuar" in response
        assert "complet" not in response


def test_response_planner_blocked_object_offers_a_short_alternative() -> None:
    response = (
        DialogueResponsePlanner().for_blocked({"reason": "object not found"}).lower()
    )

    assert "no localizo ese objeto" in response
    assert "otro" in response
    assert "object not found" not in response
