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


def test_response_planner_humanizes_confirmation_targets() -> None:
    response = DialogueResponsePlanner().for_confirmation("go", "safe_zone").lower()

    assert "zona segura" in response
    assert "safe_zone" not in response
    assert "antes de continuar" in response
    assert "complet" not in response


def test_response_planner_describes_runtime_progress_without_internal_names() -> None:
    response = (
        DialogueResponsePlanner()
        .for_action_state(
            {
                "action_id": "nav2_action_004",
                "action": "go_to_pose",
                "phase": "navigating",
                "goal_label": "safe_zone",
                "message": "NAV2 status=2 goal_frame=map",
                "suggested_next_actions": ["report_status", "stop"],
            }
        )
        .lower()
    )

    assert "zona segura" in response
    assert "avanzando" in response
    assert "pedirme el estado" in response
    assert "nav2" not in response
    assert "go_to_pose" not in response
    assert "goal_frame" not in response
    assert "complet" not in response


def test_response_planner_action_state_explains_block_and_next_step() -> None:
    response = (
        DialogueResponsePlanner()
        .for_action_state(
            {
                "action_id": "blocked-1",
                "action": "go_to_pose",
                "phase": "blocked",
                "message": "TFG_NAV2_TF_LOCALIZATION_UNAVAILABLE /cmd_vel",
                "suggested_next_actions": ["report_status", "stop"],
            }
        )
        .lower()
    )

    assert "posicion suficientemente fiable" in response
    assert "pedirme el estado" in response
    assert "tfg" not in response
    assert "nav2" not in response
    assert "/cmd_vel" not in response
    assert "complet" not in response


def test_response_planner_claims_completion_only_from_completed_state() -> None:
    planner = DialogueResponsePlanner()
    base_state = {
        "action_id": "photo-1",
        "action": "take_snapshot",
        "suggested_next_actions": ["new_task"],
    }

    accepted = planner.for_action_state({**base_state, "phase": "accepted"}).lower()
    completed = planner.for_action_state({**base_state, "phase": "completed"}).lower()

    assert "complet" not in accepted
    assert any(token in completed for token in ("complet", "termin", "acabado"))
    assert "otra tarea" in completed
