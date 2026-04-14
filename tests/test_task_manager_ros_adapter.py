from intent_parser import CommandAction, CommandTarget, HighLevelCommand
from safety_supervisor import SafetyDecision
from task_manager import (
    CommandOutcome,
    build_outcome_message,
    dump_execution,
    dump_parameters,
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
    assert (
        build_outcome_message(command, executed_outcome)
        == "Ejecutado gripper_open sobre arm."
    )
