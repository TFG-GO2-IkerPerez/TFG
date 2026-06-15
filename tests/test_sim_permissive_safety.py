"""Tests offline del modo simulacion permisiva (TFG_SIM_PERMISSIVE).

En sim, seguro pero NO bloqueante: lo permitido se ejecuta sin confirmacion y con
geofence amplio. Lo invalido (UNKNOWN, parametros <=0, parada) sigue bloqueado.
HARDWARE_* ignora el flag: sus puertas siguen intactas.
"""

from __future__ import annotations

import pytest

from intent_parser import CommandAction, CommandTarget, HighLevelCommand
from safety_supervisor import SafetySupervisor


def _cmd(
    action: CommandAction,
    target: CommandTarget = CommandTarget.BASE,
    **params: object,
) -> HighLevelCommand:
    return HighLevelCommand(
        raw_text="x",
        normalized_text="x",
        action=action,
        target=target,
        parameters=params,
        confidence=0.9,
        source="test",
    )


def test_permissive_executes_long_move_without_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TFG_SIM_PERMISSIVE", "1")
    sup = SafetySupervisor(target_mode="SIMULATION")
    decision = sup.evaluate(_cmd(CommandAction.MOVE_FORWARD, distance_m=2.5))
    assert decision.allowed is True
    assert decision.requires_confirmation is False


def test_permissive_allows_far_nav_goal_without_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TFG_SIM_PERMISSIVE", "1")
    sup = SafetySupervisor(target_mode="SIMULATION")
    decision = sup.evaluate(_cmd(CommandAction.GO_TO_POSE, x_m=6.0, y_m=6.0))
    assert decision.allowed is True
    assert decision.requires_confirmation is False


def test_permissive_allows_arm_without_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TFG_SIM_PERMISSIVE", "1")
    sup = SafetySupervisor(target_mode="SIMULATION")
    decision = sup.evaluate(_cmd(CommandAction.GRIPPER_OPEN, target=CommandTarget.ARM))
    assert decision.allowed is True
    assert decision.requires_confirmation is False


def test_permissive_still_blocks_invalid_params(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TFG_SIM_PERMISSIVE", "1")
    sup = SafetySupervisor(target_mode="SIMULATION")
    assert (
        sup.evaluate(_cmd(CommandAction.MOVE_FORWARD, distance_m=0.0)).allowed is False
    )


def test_permissive_still_blocks_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TFG_SIM_PERMISSIVE", "1")
    sup = SafetySupervisor(target_mode="SIMULATION")
    decision = sup.evaluate(_cmd(CommandAction.UNKNOWN, target=CommandTarget.UNKNOWN))
    assert decision.allowed is False


def test_permissive_keeps_stop_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TFG_SIM_PERMISSIVE", "1")
    sup = SafetySupervisor(target_mode="SIMULATION")
    assert sup.evaluate(_cmd(CommandAction.STOP, target=CommandTarget.SYSTEM)).allowed


def test_default_simulation_unchanged_without_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TFG_SIM_PERMISSIVE", raising=False)
    sup = SafetySupervisor(target_mode="SIMULATION")
    decision = sup.evaluate(_cmd(CommandAction.MOVE_FORWARD, distance_m=2.0))
    # Comportamiento estricto previo: un movimiento largo pide confirmacion.
    assert decision.allowed is True
    assert decision.requires_confirmation is True


def test_hardware_ignores_permissive_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TFG_SIM_PERMISSIVE", "1")
    sup = SafetySupervisor(target_mode="HARDWARE")
    assert sup.simulation_permissive is False
    # En hardware sin perfil real, el movimiento sigue bloqueado (no permisivo).
    assert (
        sup.evaluate(_cmd(CommandAction.MOVE_FORWARD, distance_m=2.0)).allowed is False
    )
