"""Integracion end-to-end del pipeline de seguridad real del Go2 (offline).

Prueba que las piezas COMPONEN, sin robot ni publicar nada real:
  comando -> SafetySupervisor (decision) -> UnitreeRealRuntime (envelope auditado)
  -> EnvelopeTranslator -> DryRunBridge,
y el MotionSafetyGate para el camino de streaming /cmd_vel.

Los tests unitarios cubren cada modulo por separado; este garantiza que el
contrato entre capas encaja (api_id, category, routing, gates).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from go2_bridge.envelope_translator import DryRunBridge, Go2Bridge
from intent_parser import CommandAction, CommandTarget, HighLevelCommand
from safety_supervisor import SafetySupervisor
from task_manager.go2_slam_adapter import Go2SlamAdapter
from task_manager.motion_safety_gate import build_motion_safety_gate
from task_manager.runtime import UnitreeRealRuntime


def _cmd(
    action: CommandAction,
    target: CommandTarget,
    parameters: dict[str, object] | None = None,
) -> HighLevelCommand:
    return HighLevelCommand(
        raw_text="cmd",
        normalized_text="cmd",
        action=action,
        target=target,
        parameters=parameters or {},
        confidence=0.95,
        source="test",
    )


def _audit_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", mode)
    if mode in {"HARDWARE_ARM_LAB", "HARDWARE_FULL_LAB"}:
        evidence_path = tmp_path / "d1-installation.json"
        evidence_path.write_text(
            '{"schema": "tfg.d1.hardware-arm-installation.v1", '
            '"installed": true, "calibrated": true, '
            '"moveit_validated": true, "physical_stop_verified": true}\n',
            encoding="utf-8",
        )
        monkeypatch.setenv("TFG_D1_HARDWARE_ARM_CAPABILITY_ENABLE", "1")
        monkeypatch.setenv(
            "TFG_D1_HARDWARE_ARM_INSTALLATION_EVIDENCE", str(evidence_path)
        )
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv("TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "cmd.jsonl"))


def test_stop_flows_supervisor_runtime_bridge(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _audit_env(monkeypatch, tmp_path, "HARDWARE_MICRO_LAB")
    supervisor = SafetySupervisor()
    runtime = UnitreeRealRuntime()
    bridge = Go2Bridge(publisher=DryRunBridge())

    command = _cmd(CommandAction.STOP, CommandTarget.BASE)
    assert supervisor.evaluate(command).allowed is True

    envelope = runtime.execute(command)
    vendor = bridge.handle_envelope(envelope)

    assert envelope["vendor_routing"]["api_name"] == "StopMove"
    assert vendor.api_id == 1003
    assert vendor.is_stop is True
    assert bridge.publisher.sent == [vendor]


def test_micro_move_flows_capped_to_sport_move(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _audit_env(monkeypatch, tmp_path, "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    supervisor = SafetySupervisor()
    runtime = UnitreeRealRuntime()
    bridge = Go2Bridge(publisher=DryRunBridge())

    # distance_m: lo evalua el SafetySupervisor (micro <= 0.2 m) y el runtime
    # la convierte en un Move relativo acotado con StopMove final.
    command = _cmd(
        CommandAction.MOVE_FORWARD, CommandTarget.BASE, {"distance_m": 0.2, "vx": 0.9}
    )
    command.command_id = "voice-pipeline-1"
    decision = supervisor.evaluate(command)
    assert decision.allowed is True
    assert decision.requires_confirmation is True

    envelope = runtime.execute(command)
    vendor = bridge.handle_envelope(envelope)

    assert vendor.api_id == 1008
    assert vendor.is_stop is False
    assert vendor.parameters["vx"] == pytest.approx(0.12)
    assert vendor.parameters["dx_m"] == pytest.approx(0.2)
    assert vendor.parameters["bounded"] is True
    assert vendor.parameters["stop_after"] is True
    assert envelope["command_id"] == "voice-pipeline-1"


def test_uslam_navigation_flows_to_bridge(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    bridge = Go2Bridge(publisher=DryRunBridge())
    descriptor = Go2SlamAdapter().navigate_to("punto_3")

    vendor = bridge.handle_envelope(descriptor)

    assert vendor.transport == "uslam_string"
    assert vendor.command_string == "navigation/start/punto_3"
    assert vendor.topic == "rt/uslam/client_command"


def test_arm_command_is_blocked_end_to_end_in_real_runtime(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _audit_env(monkeypatch, tmp_path, "HARDWARE_ARM_LAB")
    supervisor = SafetySupervisor()
    runtime = UnitreeRealRuntime()

    command = _cmd(CommandAction.GRIPPER_OPEN, CommandTarget.ARM)
    decision = supervisor.evaluate(command)
    assert decision.allowed is False
    assert decision.requires_confirmation is False
    assert "exclusivamente en simulacion" in str(decision.reason)

    with pytest.raises(RuntimeError, match="solo en simulacion"):
        runtime.execute(command)


def test_motion_safety_gate_composes_with_pipeline() -> None:
    t = {"v": 0.0}
    gate = build_motion_safety_gate(clock=lambda: t["v"])

    # Recien construido: enlace sin heartbeat -> LOST -> Move bloqueado, parada no.
    assert gate.allows_move().allowed is False
    assert gate.allows_stop() is True

    # Cableamos estado seguro en todas las barreras. El enlace quedo LATCHED en
    # LOST (sin auto-resume): un heartbeat no basta, hay que reconocer la reconexion.
    gate.link_watchdog.heartbeat()
    assert gate.link_watchdog.acknowledge_reconnect() is True
    gate.obstacle_interlock.update(1.5)
    gate.health_guard.update(battery_soc=0.9, motor_temp_c=40.0)
    gate.motion_mode_gate.update("ai")
    decision = gate.allows_move(forward=True, x=0.0, y=0.0, dx=0.1, dy=0.0)
    assert decision.allowed is True

    # Un fallo de salud vuelve a bloquear el Move, nunca la parada.
    gate.health_guard.update(fault=True)
    assert gate.allows_move().allowed is False
    assert gate.allows_stop() is True
