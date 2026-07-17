"""D1 arm capability policy: the project keeps hardware permanently closed."""

from __future__ import annotations

import pytest

from intent_parser import CommandAction, CommandTarget, HighLevelCommand
from safety_supervisor import SafetySupervisor


def _command(
    action: CommandAction,
    target: CommandTarget = CommandTarget.ARM,
    **parameters: object,
) -> HighLevelCommand:
    return HighLevelCommand(
        raw_text=action.value,
        normalized_text=action.value,
        action=action,
        target=target,
        parameters=parameters,
        confidence=1.0,
        source="test",
    )


@pytest.mark.parametrize(
    "command",
    (
        _command(CommandAction.ARM_READY),
        _command(CommandAction.ARM_STOW),
        _command(CommandAction.GRIPPER_OPEN),
        _command(CommandAction.GRIPPER_CLOSE),
        _command(CommandAction.GRASP_OBJECT, object_class="bottle"),
        _command(
            CommandAction.PRESS_BUTTON,
            object_class="button",
            target_name="button_red",
        ),
        _command(
            CommandAction.PUSH_OBJECT,
            target=CommandTarget.BASE,
            object_class="ball",
            distance_m=0.20,
        ),
    ),
)
def test_hardware_d1_actions_fail_closed_when_arm_is_not_installed(
    monkeypatch: pytest.MonkeyPatch, command: HighLevelCommand
) -> None:
    monkeypatch.delenv("TFG_D1_HARDWARE_ARM_CAPABILITY_ENABLE", raising=False)
    supervisor = SafetySupervisor(
        target_mode="HARDWARE",
        real_arm_enabled=True,
        real_full_enabled=True,
    )

    decision = supervisor.evaluate(command)

    assert decision.allowed is False
    assert decision.requires_confirmation is False
    assert decision.safety_level == "blocked"
    assert "exclusivamente en simulacion" in str(decision.reason)
    assert "Puedo navegar" in str(decision.reason)
    assert "TFG_" not in str(decision.reason)


def test_hardware_d1_capability_flag_alone_does_not_enable_arm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TFG_D1_HARDWARE_ARM_CAPABILITY_ENABLE", "1")
    supervisor = SafetySupervisor(target_mode="HARDWARE", real_arm_enabled=True)

    decision = supervisor.evaluate(_command(CommandAction.GRIPPER_OPEN))

    assert decision.allowed is False
    assert decision.requires_confirmation is False
    assert "exclusivamente en simulacion" in str(decision.reason)


def test_hardware_d1_capability_rejects_even_complete_offline_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    evidence = tmp_path / "d1-installation.json"
    evidence.write_text(
        '{"schema": "tfg.d1.hardware-arm-installation.v1", '
        '"installed": true, "calibrated": true, '
        '"moveit_validated": true, "physical_stop_verified": true}\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("TFG_D1_HARDWARE_ARM_CAPABILITY_ENABLE", "1")
    monkeypatch.setenv("TFG_D1_HARDWARE_ARM_INSTALLATION_EVIDENCE", str(evidence))
    supervisor = SafetySupervisor(target_mode="HARDWARE", real_arm_enabled=True)

    decision = supervisor.evaluate(_command(CommandAction.GRIPPER_OPEN))

    assert decision.allowed is False
    assert decision.requires_confirmation is False
    assert decision.safety_level == "blocked"
    assert "exclusivamente en simulacion" in str(decision.reason)


def test_simulation_keeps_arm_actions_when_hardware_d1_capability_is_closed() -> None:
    supervisor = SafetySupervisor(
        target_mode="SIMULATION", hardware_arm_capability_enabled=False
    )

    decision = supervisor.evaluate(_command(CommandAction.GRIPPER_OPEN))

    assert decision.allowed is True
    assert decision.requires_confirmation is True


def test_hardware_stop_status_and_navigation_are_not_arm_capability_gated() -> None:
    supervisor = SafetySupervisor(
        target_mode="HARDWARE",
        real_navigation_enabled=True,
        hardware_arm_capability_enabled=False,
    )

    stop = supervisor.evaluate(_command(CommandAction.STOP, CommandTarget.SYSTEM))
    status = supervisor.evaluate(_command(CommandAction.STATUS, CommandTarget.SYSTEM))
    navigation = supervisor.evaluate(
        _command(CommandAction.GO_TO_POSE, CommandTarget.BASE, x_m=1.0, y_m=0.0)
    )

    assert stop.allowed is True
    assert status.allowed is True
    assert navigation.allowed is True
    assert navigation.requires_confirmation is True
