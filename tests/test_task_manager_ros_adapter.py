from intent_parser import CommandAction, CommandTarget, HighLevelCommand
from safety_supervisor import SafetyDecision
from task_manager import (
    CommandOutcome,
    build_outcome_message,
    dump_execution,
    dump_parameters,
)
from task_manager.ros_adapter import EXECUTED_ACTION_MESSAGES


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
    # nombra la tarea hecha y ofrece continuacion (queja del usuario en pruebas).
    executed_message = build_outcome_message(command, executed_outcome)
    assert executed_message == EXECUTED_ACTION_MESSAGES[CommandAction.GRIPPER_OPEN]
    assert "sobre arm" not in executed_message
    assert "pinza" in executed_message.lower()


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


def test_unknown_action_falls_back_to_rich_generic_message() -> None:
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
    assert "Hecho" in message
    assert "siguiente tarea" in message
