from intent_parser import CommandAction, CommandTarget, HighLevelCommand
from safety_supervisor import SafetyDecision
from task_manager import (
    CommandOutcome,
    build_outcome_message,
    dump_execution,
    dump_parameters,
)
from task_manager import phrasebook
from task_manager.ros_adapter import EXECUTED_ACTION_MESSAGES


_TECHNICAL_PUBLIC_TERMS = (
    "mock",
    "contrato",
    "grafo",
    "base real",
    "action id",
    "action_id",
    "nav2",
    "bridge",
    "telemetria ros",
    "odometria",
    "d1",
)


def test_dump_parameters_returns_stable_json() -> None:
    command = HighLevelCommand(
        raw_text="robot avanza",
        normalized_text="robot avanza",
        action=CommandAction.MOVE_FORWARD,
        target=CommandTarget.BASE,
        parameters={"distance_m": 0.5, "speed": "slow"},
        confidence=0.9,
        source="test",
    )

    payload = dump_parameters(command)

    assert payload == '{"distance_m": 0.5, "speed": "slow"}'


def test_dump_execution_returns_empty_json_when_missing() -> None:
    outcome = CommandOutcome(
        accepted=False,
        executed=False,
        requires_confirmation=False,
        state_before="idle",
        state_after="idle",
        safety=SafetyDecision(allowed=False, safety_level="blocked", reason="invalid"),
        execution=None,
    )

    assert dump_execution(outcome) == "{}"


def test_build_outcome_message_covers_confirmation_and_execution() -> None:
    command = HighLevelCommand(
        raw_text="abre pinza",
        normalized_text="abre pinza",
        action=CommandAction.GRIPPER_OPEN,
        target=CommandTarget.ARM,
        parameters={},
        confidence=0.8,
        source="test",
    )
    confirm_outcome = CommandOutcome(
        accepted=False,
        executed=False,
        requires_confirmation=True,
        state_before="idle",
        state_after="awaiting_confirmation",
        safety=SafetyDecision(
            allowed=True,
            requires_confirmation=True,
            safety_level="confirm",
            reason="Las acciones del brazo requieren confirmacion humana.",
        ),
        execution=None,
    )
    executed_outcome = CommandOutcome(
        accepted=True,
        executed=True,
        requires_confirmation=False,
        state_before="idle",
        state_after="idle",
        safety=SafetyDecision(allowed=True),
        execution={"ok": True},
    )

    assert "confirmacion" in build_outcome_message(command, confirm_outcome).lower()
    # La confirmacion de ejecucion ya no es la frase sosa "Ejecutado X sobre Y":
    # nombra la tarea o usa una variante natural del mismo estilo (sin "X sobre Y").
    executed_message = build_outcome_message(command, executed_outcome)
    allowed = {
        EXECUTED_ACTION_MESSAGES[CommandAction.GRIPPER_OPEN],
        *phrasebook.IMMEDIATE_CONFIRMATIONS,
    }
    assert executed_message in allowed
    assert "sobre arm" not in executed_message
    assert len(executed_message) >= 20
    assert "complet" not in executed_message.lower()
    assert "ya termine" not in executed_message.lower()
    # La frase canonica de la pinza sigue siendo especifica.
    assert "pinza" in EXECUTED_ACTION_MESSAGES[CommandAction.GRIPPER_OPEN].lower()


def test_build_outcome_message_never_claims_physical_completion_on_dispatch() -> None:
    command = HighLevelCommand(
        raw_text="avanza diez centimetros",
        normalized_text="avanza diez centimetros",
        action=CommandAction.MOVE_FORWARD,
        target=CommandTarget.BASE,
        parameters={"distance_m": 0.1},
        confidence=0.95,
        source="test",
    )
    outcome = CommandOutcome(
        accepted=True,
        executed=True,
        requires_confirmation=False,
        state_before="executing",
        state_after="idle",
        safety=SafetyDecision(allowed=True),
        execution={
            "mode": "hardware",
            "transport": "ros2_topic",
            "command_id": "dispatch-message-1",
            "hardware_command_sent": False,
            "ros_command_published": True,
            "hardware_command_state": "ros_published_unconfirmed",
            "hardware_command_reason": "ros_published_unconfirmed",
        },
    )

    message = build_outcome_message(command, outcome)

    lowered = message.lower()
    assert "orden validada" in lowered
    assert "aun no ha terminado" in lowered


def test_build_outcome_message_varies_confirmation_across_utterances() -> None:
    # Variacion natural: distintas formas de pedir lo mismo no dan siempre la
    # misma frase de confirmacion.
    executed = CommandOutcome(
        accepted=True,
        executed=True,
        requires_confirmation=False,
        state_before="idle",
        state_after="idle",
        safety=SafetyDecision(allowed=True),
        execution={"ok": True},
    )
    utterances = [
        "abre la pinza",
        "abre pinza por favor",
        "robot abre la pinza",
        "puedes abrir la pinza",
        "venga abre la pinza",
        "abre la garra",
        "suelta",
        "abre",
    ]
    messages = set()
    for text in utterances:
        command = HighLevelCommand(
            raw_text=text,
            normalized_text=text,
            action=CommandAction.GRIPPER_OPEN,
            target=CommandTarget.ARM,
            parameters={},
            confidence=0.8,
            source="test",
        )
        messages.add(build_outcome_message(command, executed))
    assert len(messages) >= 2


def test_executed_messages_cover_every_action_and_are_rich() -> None:
    # Anti-deriva: toda accion ejecutable (no UNKNOWN) tiene confirmacion rica.
    for action in CommandAction:
        if action is CommandAction.UNKNOWN:
            continue
        assert action in EXECUTED_ACTION_MESSAGES, action
    for action, text in EXECUTED_ACTION_MESSAGES.items():
        assert len(text) >= 40, action
        assert "sobre" not in text or "." in text  # no es el patron plano X sobre Y
    # Variadas: no se reutiliza la misma frase salvo el par status/report_status.
    distinct = set(EXECUTED_ACTION_MESSAGES.values())
    assert len(distinct) >= len(EXECUTED_ACTION_MESSAGES) - 1


def test_executed_messages_do_not_expose_internal_terms() -> None:
    for action, text in EXECUTED_ACTION_MESSAGES.items():
        lowered = text.lower()
        assert not any(term in lowered for term in _TECHNICAL_PUBLIC_TERMS), (
            action,
            text,
        )


def test_dispatch_message_does_not_expose_transport_details() -> None:
    command = HighLevelCommand(
        raw_text="avanza",
        normalized_text="avanza",
        action=CommandAction.MOVE_FORWARD,
        target=CommandTarget.BASE,
        parameters={},
        confidence=1.0,
        source="test",
    )
    outcome = CommandOutcome(
        accepted=True,
        executed=True,
        requires_confirmation=False,
        state_before="idle",
        state_after="idle",
        safety=SafetyDecision(allowed=True),
        execution={"mode": "hardware", "transport": "ros2_topic"},
    )

    message = build_outcome_message(command, outcome).lower()

    assert "orden validada" in message
    assert not any(term in message for term in _TECHNICAL_PUBLIC_TERMS)


def test_long_running_messages_do_not_claim_completion() -> None:
    long_running_actions = {
        CommandAction.MOVE_FORWARD,
        CommandAction.MOVE_BACKWARD,
        CommandAction.TURN_LEFT,
        CommandAction.TURN_RIGHT,
        CommandAction.GO_TO_POSE,
        CommandAction.RETURN_HOME,
        CommandAction.APPROACH_MARKER,
        CommandAction.FIND_VISUAL_TARGET,
        CommandAction.PATROL_ROUTE,
        CommandAction.PATROL_HAZARDOUS_ZONES,
        CommandAction.EXPLORE_ENVIRONMENT,
        CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE,
        CommandAction.INSPECT_HAZARD_ZONE,
        CommandAction.GO_TO_CHARGING_STATION,
    }
    premature_terms = (
        "he llegado",
        "he avanzado",
        "he retrocedido",
        "ruta de patrulla completada",
        "exploracion del entorno completada",
        "inspeccion de la zona de riesgo registrada",
        "estoy de vuelta",
    )
    for action in long_running_actions:
        text = EXECUTED_ACTION_MESSAGES[action].lower()
        assert any(
            prefix in text for prefix in ("orden recibida", "emergencia recibida")
        ), action
        assert not any(term in text for term in premature_terms), (action, text)


def test_unknown_action_falls_back_to_non_terminal_generic_message() -> None:
    command = HighLevelCommand(
        raw_text="???",
        normalized_text="???",
        action=CommandAction.UNKNOWN,
        target=CommandTarget.UNKNOWN,
        parameters={},
        confidence=0.0,
        source="test",
    )
    executed_outcome = CommandOutcome(
        accepted=True,
        executed=True,
        requires_confirmation=False,
        state_before="idle",
        state_after="idle",
        safety=SafetyDecision(allowed=True),
        execution={"ok": True},
    )
    message = build_outcome_message(command, executed_outcome)
    assert "voy a realizarla" in message
    assert "avisare cuando termine" in message
    assert "hecho" not in message.lower()
    assert "complet" not in message.lower()
    assert "unknown" not in message.lower()
