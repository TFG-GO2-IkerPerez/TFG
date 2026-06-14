"""Tests offline del esqueleto del publisher WebRTC del bridge Go2.

Verifican el contrato sin conexion real: construccion del request Sport/uSLAM,
re-validacion (acrobacias, api_id), y los gates fail-closed (armado, seam de
conexion, parada exenta de armado).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from go2_bridge.envelope_translator import DryRunBridge, Go2Bridge, VendorCommand
from go2_bridge.webrtc_publisher import WebRtcBridgePublisher
from task_manager.runtime import UnitreeRealRuntime


class FakeConnection:
    """BridgeConnection de prueba: registra requests, no toca el robot."""

    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []

    def send(self, request: dict[str, object]) -> None:
        self.sent.append(request)


def _move(api_id: int = 1008, **params: float) -> VendorCommand:
    return VendorCommand(
        transport="sport_api",
        topic="rt/api/sport/request",
        api_id=api_id,
        api_name="Move",
        parameters=params or {"vx": 0.1},
        is_stop=False,
    )


def _stop() -> VendorCommand:
    return VendorCommand(
        transport="sport_api",
        topic="rt/api/sport/request",
        api_id=1003,
        api_name="StopMove",
        is_stop=True,
    )


# --------------------------------------------------------------------------- #
# build_request (puro)                                                        #
# --------------------------------------------------------------------------- #
def test_build_request_sport_move_shapes_header_and_parameter() -> None:
    pub = WebRtcBridgePublisher()
    request = pub.build_request(_move(vx=0.12))
    assert request["topic"] == "rt/api/sport/request"
    assert request["request"]["header"]["identity"]["api_id"] == 1008
    assert '"vx": 0.12' in request["request"]["parameter"]
    assert request["verify_on_robot"] is True


def test_build_request_stopmove_has_empty_parameter() -> None:
    request = WebRtcBridgePublisher().build_request(_stop())
    assert request["request"]["header"]["identity"]["api_id"] == 1003
    assert request["request"]["parameter"] == "{}"
    assert request["is_stop"] is True


def test_build_request_uslam_carries_command_string() -> None:
    vc = VendorCommand(
        transport="uslam_string",
        topic="rt/uslam/client_command",
        command_string="navigation/start/punto_3",
    )
    request = WebRtcBridgePublisher().build_request(vc)
    assert request["topic"] == "rt/uslam/client_command"
    assert request["request"] == "navigation/start/punto_3"


def test_build_request_rejects_acrobatics_and_missing_api_id() -> None:
    pub = WebRtcBridgePublisher()
    flip = VendorCommand(
        transport="sport_api",
        topic="rt/api/sport/request",
        api_id=1,
        api_name="FrontFlip",
    )
    with pytest.raises(ValueError, match="acrobacia"):
        pub.build_request(flip)
    no_id = VendorCommand(
        transport="sport_api",
        topic="rt/api/sport/request",
        api_id=None,
        api_name="Move",
    )
    with pytest.raises(ValueError, match="api_id"):
        pub.build_request(no_id)


def test_request_ids_increment() -> None:
    pub = WebRtcBridgePublisher()
    r1 = pub.build_request(_move())
    r2 = pub.build_request(_move())
    assert (
        r2["request"]["header"]["identity"]["id"]
        > r1["request"]["header"]["identity"]["id"]
    )


# --------------------------------------------------------------------------- #
# publish (fail-closed)                                                       #
# --------------------------------------------------------------------------- #
def test_publish_without_connection_marks_lab_seam() -> None:
    pub = WebRtcBridgePublisher(armed=True)  # armado pero sin conexion
    with pytest.raises(NotImplementedError, match="SEAM DE LABORATORIO"):
        pub.publish(_move())


def test_publish_move_requires_armed() -> None:
    pub = WebRtcBridgePublisher(connection=FakeConnection(), armed=False)
    with pytest.raises(RuntimeError, match="no armado"):
        pub.publish(_move())
    assert pub._connection.sent == []  # nada enviado


def test_publish_stop_bypasses_armed() -> None:
    conn = FakeConnection()
    pub = WebRtcBridgePublisher(connection=conn, armed=False)
    pub.publish(_stop())  # la parada no requiere armado
    assert len(conn.sent) == 1
    assert conn.sent[0]["is_stop"] is True


def test_publish_move_when_armed_and_connected_sends() -> None:
    conn = FakeConnection()
    pub = WebRtcBridgePublisher(connection=conn, armed=True)
    pub.publish(_move(vx=0.1))
    assert len(conn.sent) == 1
    assert conn.sent[0]["request"]["header"]["identity"]["api_id"] == 1008


def test_robot_ip_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TFG_GO2_ROBOT_IP", "192.168.123.161")
    pub = WebRtcBridgePublisher()
    assert pub.robot_ip == "192.168.123.161"
    assert pub.status()["connected"] is False


# --------------------------------------------------------------------------- #
# end-to-end: envelope real del runtime -> bridge -> publisher WebRTC         #
# --------------------------------------------------------------------------- #
def test_runtime_envelope_flows_to_webrtc_publisher(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv("TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "cmd.jsonl"))
    runtime = UnitreeRealRuntime()
    conn = FakeConnection()
    bridge = Go2Bridge(publisher=WebRtcBridgePublisher(connection=conn, armed=True))

    envelope = runtime.execute_locomotion_gait("move_forward", {"vx": 0.9})
    bridge.handle_envelope(envelope)

    assert len(conn.sent) == 1
    sent = conn.sent[0]
    assert sent["topic"] == "rt/api/sport/request"
    assert sent["request"]["header"]["identity"]["api_id"] == 1008
    # velocidad ya capada en el envelope del runtime (micro_lab 0.12).
    assert '"vx": 0.12' in sent["request"]["parameter"]


def test_dry_run_still_available_for_offline_rehearsal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # El DryRunBridge sigue sirviendo para ensayo sin robot ni conexion.
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv("TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "cmd.jsonl"))
    runtime = UnitreeRealRuntime()
    bridge = Go2Bridge(publisher=DryRunBridge())
    vendor = bridge.handle_envelope(runtime.trigger_emergency_stop())
    assert vendor.is_stop is True
