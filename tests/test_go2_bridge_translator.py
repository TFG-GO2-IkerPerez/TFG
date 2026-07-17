"""Tests offline del contrato/stub del bridge Go2: traduce el envelope REAL que
emite UnitreeRealRuntime (validacion end-to-end runtime -> bridge), sin publicar.
"""

from __future__ import annotations

import math

import pytest

from go2_bridge.envelope_translator import (
    GO2_BRIDGE_TOPIC,
    DryRunBridge,
    EnvelopeTranslator,
    Go2Bridge,
    ScanStep,
    VendorCommand,
    plan_scan_segments,
)
from task_manager.go2_slam_adapter import Go2SlamAdapter
from task_manager.runtime import GO2_BRIDGE_TOPIC as RUNTIME_BRIDGE_TOPIC
from task_manager.runtime import UnitreeRealRuntime


def _runtime(monkeypatch, tmp_path):
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv("TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "cmd.jsonl"))
    return UnitreeRealRuntime()


def _explicit_lidar_scan(runtime: UnitreeRealRuntime) -> dict:
    """Build the opt-in bounded scan used by bridge-only tests."""
    return runtime.execute_environment_scan(
        {"mode": "lidar_coverage", "total_yaw_rad": math.tau}
    )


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


def _move_envelope(capped: dict, parameters: dict | None = None) -> dict:
    return {
        "schema": "tfg.go2.real_command.v1",
        "topic": GO2_BRIDGE_TOPIC,
        "category": "locomotion",
        "vendor_routing": {
            "api_name": "Move",
            "api_id": 1008,
            "is_stop": False,
            "capped_velocity": capped,
        },
        "parameters": parameters or {},
    }


def test_bridge_rejects_overcap_angular_velocity_independently() -> None:
    # Aunque el envelope venga "firmado" por el runtime con vyaw=5.0, el bridge
    # aplica su propio techo y lo rechaza fail-closed (defensa en profundidad real).
    envelope = _move_envelope({"vx": 0.0, "vy": 0.0, "vyaw": 5.0})
    with pytest.raises(ValueError, match="techo del bridge"):
        EnvelopeTranslator().translate(envelope)


def test_bridge_rejects_overcap_linear_velocity_independently() -> None:
    envelope = _move_envelope({"vx": 9.0, "vy": 0.0, "vyaw": 0.0})
    with pytest.raises(ValueError, match="techo del bridge"):
        EnvelopeTranslator().translate(envelope)


def test_bridge_rejects_overcap_scan_angular_speed() -> None:
    envelope = _move_envelope(
        {"vx": 0.0, "vy": 0.0, "vyaw": 0.25},
        parameters={"angular_speed_rad_s": 7.0},
    )
    with pytest.raises(ValueError, match="techo del bridge"):
        EnvelopeTranslator().translate(envelope)


def test_bridge_accepts_bounded_scan_envelope(monkeypatch, tmp_path) -> None:
    # El barrido 360 real del runtime pasa el techo del bridge y conserva su
    # metadata de segmentos (envelope bien formado, no se rechaza).
    runtime = _runtime(monkeypatch, tmp_path)
    envelope = _explicit_lidar_scan(runtime)

    vc = EnvelopeTranslator().translate(envelope)

    assert vc.transport == "sport_api"
    assert vc.parameters.get("scan_pattern")
    assert int(vc.parameters.get("segment_count", 0)) > 0
    assert abs(float(vc.parameters["vyaw"])) <= 1.5


def test_scan_envelope_expands_into_finite_braked_sequence(
    monkeypatch, tmp_path
) -> None:
    # El barrido 360 NO se ejecuta como un giro unico: se expande en una secuencia
    # FINITA de rotaciones acotadas, cada una seguida de un freno, terminando parado.
    runtime = _runtime(monkeypatch, tmp_path)
    envelope = _explicit_lidar_scan(runtime)
    segment_count = int(envelope["parameters"]["segment_count"])

    dry = DryRunBridge()
    sent = Go2Bridge(publisher=dry, sleep_fn=lambda _: None).handle_scan_envelope(
        envelope
    )

    moves = [command for command in sent if not command.is_stop]
    stops = [command for command in sent if command.is_stop]
    assert len(moves) == segment_count  # una rotacion acotada por segmento
    assert len(stops) == segment_count  # un freno por segmento
    assert sent[-1].is_stop  # termina frenado, nunca giro indefinido
    assert dry.sent == sent  # se publico exactamente la secuencia planificada
    assert all(abs(float(c.parameters["vyaw"])) <= 1.5 for c in moves)
    total_yaw = sum(abs(float(c.parameters["segment_yaw_rad"])) for c in moves)
    assert total_yaw == pytest.approx(
        float(envelope["parameters"]["absolute_total_yaw_rad"]), rel=1e-3
    )


def test_handle_envelope_autodetects_scan_and_publishes_sequence(
    monkeypatch, tmp_path
) -> None:
    # El camino normal del nodo (handle_envelope) tambien expande el barrido.
    runtime = _runtime(monkeypatch, tmp_path)
    envelope = _explicit_lidar_scan(runtime)
    segment_count = int(envelope["parameters"]["segment_count"])

    dry = DryRunBridge()
    Go2Bridge(publisher=dry, sleep_fn=lambda _: None).handle_envelope(envelope)

    assert len([c for c in dry.sent if c.is_stop]) == segment_count
    assert dry.sent[-1].is_stop


def test_legacy_unbounded_move_is_rejected_without_publish(
    monkeypatch, tmp_path
) -> None:
    runtime = _runtime(monkeypatch, tmp_path)
    envelope = runtime.execute_locomotion_gait("move_forward", {"vx": 0.1})
    dry = DryRunBridge()
    with pytest.raises(ValueError, match="bounded=true"):
        Go2Bridge(publisher=dry, sleep_fn=lambda _: None).handle_scan_envelope(envelope)
    assert dry.sent == []


def test_plan_scan_segments_is_pure_finite_and_braked(monkeypatch, tmp_path) -> None:
    runtime = _runtime(monkeypatch, tmp_path)
    envelope = _explicit_lidar_scan(runtime)
    vc = EnvelopeTranslator().translate(envelope)
    segment_count = int(envelope["parameters"]["segment_count"])

    steps = plan_scan_segments(vc)

    assert all(isinstance(step, ScanStep) for step in steps)
    assert len(steps) == 2 * segment_count
    assert steps[0].kind == "rotate" and steps[1].kind == "settle"
    assert steps[-1].command.is_stop  # la secuencia acaba frenada
    # hold_s no negativo (lo respeta el ejecutor real entre envios).
    assert all(step.hold_s >= 0.0 for step in steps)


def test_scan_execution_respects_step_holds(monkeypatch, tmp_path) -> None:
    runtime = _runtime(monkeypatch, tmp_path)
    envelope = _explicit_lidar_scan(runtime)
    expected_holds = [
        step.hold_s
        for step in plan_scan_segments(EnvelopeTranslator().translate(envelope))
        if step.hold_s > 0.0
    ]
    sleeps: list[float] = []
    dry = DryRunBridge()

    sent = Go2Bridge(publisher=dry, sleep_fn=sleeps.append).handle_scan_envelope(
        envelope
    )

    assert dry.sent == sent
    assert sleeps == expected_holds
    assert len(sleeps) == len(
        [
            step
            for step in plan_scan_segments(EnvelopeTranslator().translate(envelope))
            if step.hold_s > 0.0
        ]
    )


def test_handle_envelope_scan_respects_step_holds(monkeypatch, tmp_path) -> None:
    runtime = _runtime(monkeypatch, tmp_path)
    envelope = _explicit_lidar_scan(runtime)
    sleeps: list[float] = []

    Go2Bridge(publisher=DryRunBridge(), sleep_fn=sleeps.append).handle_envelope(
        envelope
    )

    assert sleeps
    assert all(value > 0.0 for value in sleeps)


def test_scan_plan_rejects_too_many_segments() -> None:
    command = VendorCommand(
        transport="sport_api",
        topic="rt/api/sport/request",
        api_id=1008,
        api_name="Move",
        parameters={
            "scan_pattern": "in_place_360",
            "segment_count": 1000,
            "stop_after_each_segment": True,
            "segment_duration_s": 0.1,
            "dwell_after_segment_s": 0.1,
            "vyaw": 0.2,
            "segment_yaw_rad": 0.1,
        },
        is_stop=False,
    )

    with pytest.raises(ValueError, match="segment_count"):
        plan_scan_segments(command)


def test_scan_plan_rejects_excessive_hold_time() -> None:
    command = VendorCommand(
        transport="sport_api",
        topic="rt/api/sport/request",
        api_id=1008,
        api_name="Move",
        parameters={
            "scan_pattern": "in_place_360",
            "segment_count": 2,
            "stop_after_each_segment": True,
            "segment_duration_s": 20.0,
            "dwell_after_segment_s": 0.1,
            "vyaw": 0.2,
            "segment_yaw_rad": 0.1,
        },
        is_stop=False,
    )

    with pytest.raises(ValueError, match="segment_duration_s"):
        plan_scan_segments(command)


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
