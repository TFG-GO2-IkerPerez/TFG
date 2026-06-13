"""Tests offline del contrato/stub del bridge Go2: traduce el envelope REAL que
emite UnitreeRealRuntime (validacion end-to-end runtime -> bridge), sin publicar.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from go2_bridge.envelope_translator import (
    GO2_BRIDGE_TOPIC,
    DryRunBridge,
    EnvelopeTranslator,
    Go2Bridge,
    UnimplementedBridgePublisher,
    VendorCommand,
)
from task_manager.go2_slam_adapter import Go2SlamAdapter
from task_manager.runtime import GO2_BRIDGE_TOPIC as RUNTIME_BRIDGE_TOPIC
from task_manager.runtime import UnitreeRealRuntime


def _runtime(monkeypatch, tmp_path):
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv("TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "cmd.jsonl"))
    return UnitreeRealRuntime()


def test_bridge_topic_matches_runtime_contract() -> None:
    assert GO2_BRIDGE_TOPIC == RUNTIME_BRIDGE_TOPIC


def test_translate_move_envelope_to_sport_api(monkeypatch, tmp_path) -> None:
    runtime = _runtime(monkeypatch, tmp_path)
    envelope = runtime.execute_locomotion_gait("move_forward", {"vx": 0.9, "vyaw": 0.0})

    vc = EnvelopeTranslator().translate(envelope)

    assert isinstance(vc, VendorCommand)
    assert vc.transport == "sport_api"
    assert vc.topic == "rt/api/sport/request"
    assert vc.api_id == 1008
    assert vc.is_stop is False
    assert vc.parameters.get("vx") == pytest.approx(0.12)  # capado a micro_lab.


def test_translate_stop_envelope_to_stopmove(monkeypatch, tmp_path) -> None:
    runtime = _runtime(monkeypatch, tmp_path)
    envelope = runtime.trigger_emergency_stop()

    vc = EnvelopeTranslator().translate(envelope)

    assert vc.api_id == 1003
    assert vc.api_name == "StopMove"
    assert vc.is_stop is True


def test_translate_uslam_envelope(monkeypatch, tmp_path) -> None:
    descriptor = Go2SlamAdapter().save_map("lab_a1")

    vc = EnvelopeTranslator().translate(descriptor)

    assert vc.transport == "uslam_string"
    assert vc.topic == "rt/uslam/client_command"
    assert vc.command_string == "mapping/save/lab_a1"


def test_bridge_rejects_wrong_topic(monkeypatch, tmp_path) -> None:
    runtime = _runtime(monkeypatch, tmp_path)
    envelope = runtime.execute_locomotion_gait("move_forward", {"vx": 0.1})
    envelope["topic"] = "/api/sport/request"  # topic vendor directo: prohibido.

    with pytest.raises(ValueError, match="topic fijo"):
        EnvelopeTranslator().translate(envelope)


def test_bridge_rejects_unknown_schema() -> None:
    with pytest.raises(ValueError, match="Schema"):
        EnvelopeTranslator().translate({"schema": "otro.cosa"})


def test_bridge_blocks_acrobatics_independently() -> None:
    # Envelope manipulado con una acrobacia: el bridge lo rechaza por su cuenta.
    envelope = {
        "schema": "tfg.go2.real_command.v1",
        "topic": GO2_BRIDGE_TOPIC,
        "category": "locomotion",
        "vendor_routing": {"api_name": "FrontFlip", "api_id": 1, "is_stop": False},
    }
    with pytest.raises(ValueError, match="acrobacia"):
        EnvelopeTranslator().translate(envelope)


def test_dry_run_bridge_records_without_publishing(monkeypatch, tmp_path) -> None:
    runtime = _runtime(monkeypatch, tmp_path)
    envelope = runtime.trigger_emergency_stop()
    dry = DryRunBridge()
    bridge = Go2Bridge(publisher=dry)

    vc = bridge.handle_envelope(envelope)

    assert dry.sent == [vc]
    assert vc.is_stop is True


def test_unimplemented_publisher_marks_the_lab_seam(monkeypatch, tmp_path) -> None:
    runtime = _runtime(monkeypatch, tmp_path)
    envelope = runtime.trigger_emergency_stop()
    bridge = Go2Bridge()  # publisher por defecto: sin implementar.

    with pytest.raises(NotImplementedError, match="laboratorio"):
        bridge.handle_envelope(envelope)
