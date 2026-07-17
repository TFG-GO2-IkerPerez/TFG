"""Focused offline tests for the bounded SportModeState capture analyzer."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from analyze_go2_sportmode_pcap import (
    DependencyError,
    PayloadSample,
    _decode_payload,
    extract_pcap_payloads,
    load_hex_fixture,
    main,
    summarize_payloads,
)


def _message(*, velocity=(0.01, 0.0, 0.0), yaw_speed=0.01, mode=5, gait_type=0):
    return SimpleNamespace(
        mode=mode,
        gait_type=gait_type,
        position=(1.0, 2.0, 0.1),
        body_height=0.35,
        velocity=velocity,
        yaw_speed=yaw_speed,
        imu_state=SimpleNamespace(
            quaternion=(1.0, 0.0, 0.0, 0.0),
            gyroscope=(0.01, 0.0, 0.0),
            accelerometer=(0.0, 0.0, 9.81),
            rpy=(0.0, 0.1, 0.2),
        ),
    )


def test_hex_fixture_summary_is_deterministic_and_stationary(tmp_path) -> None:
    fixture = tmp_path / "sport.hex"
    fixture.write_text(
        "# timestamp and raw payload\n" "10.0 aa\n" "10.1 bb\n" "bad-hex\n",
        encoding="ascii",
    )

    messages = {b"\xaa": _message(), b"\xbb": _message(mode=6, gait_type=1)}
    summary = summarize_payloads(
        load_hex_fixture(fixture)[0],
        source_kind="hex_fixture",
        initial_malformed_count=load_hex_fixture(fixture)[1],
        decoder=messages.__getitem__,
    )

    assert summary["sample_count"] == 2
    assert summary["malformed_count"] == 1
    assert summary["mode_set"] == [5, 6]
    assert summary["gait_type_set"] == [0, 1]
    assert summary["timing"]["sample_rate_hz"] == 10.0
    assert summary["stationary"]["assessment"] == "stationary"
    assert summary["stationary"]["thresholds"]["max_linear_speed_m_s"] == 0.05

    second = summarize_payloads(
        load_hex_fixture(fixture)[0],
        source_kind="hex_fixture",
        initial_malformed_count=1,
        decoder=messages.__getitem__,
    )
    assert json.dumps(summary, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_nonstationary_and_nonfinite_values_are_explicit() -> None:
    moving = _message(velocity=(1.0, 0.0, 0.0), yaw_speed=0.2)
    moving.imu_state.accelerometer = (float("nan"), 0.0, 9.81)
    summary = summarize_payloads(
        [PayloadSample(1.0, b"x")],
        source_kind="hex_fixture",
        decoder=lambda _: moving,
    )

    assert summary["stationary"]["assessment"] == "insufficient_data"
    assert summary["stationary"]["is_stationary"] is None
    assert summary["stats"]["imu"]["accelerometer_m_s2"]["finite_value_count"] == 2
    assert summary["stats"]["velocity"]["linear_m_s"]["max"] == [1.0, 0.0, 0.0]


def test_hex_cli_uses_only_summary_fields(tmp_path, monkeypatch, capsys) -> None:
    fixture = tmp_path / "sport.hex"
    fixture.write_text("aa\n", encoding="ascii")
    monkeypatch.setattr(
        "analyze_go2_sportmode_pcap._load_message_type",
        lambda: object,
    )
    monkeypatch.setattr(
        "analyze_go2_sportmode_pcap._decode_payload",
        lambda payload, message_type: _message(),
    )

    assert main(["--hex-fixture", str(fixture)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["read_only"] is True
    assert output["network_access"] == "none"
    assert "rtps" not in json.dumps(output).lower()


def test_pcap_reports_missing_tshark(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("analyze_go2_sportmode_pcap.shutil.which", lambda _: None)
    with pytest.raises(DependencyError, match="tshark"):
        extract_pcap_payloads(tmp_path / "capture.pcap")


def test_official_sdk_decodes_a_complete_hex_fixture() -> None:
    try:
        from unitree_sdk2py.idl.unitree_go.msg.dds_._SportModeState_ import (
            SportModeState_,
        )
        from unitree_sdk2py.idl.unitree_go.msg.dds_._IMUState_ import IMUState_
        from unitree_sdk2py.idl.unitree_go.msg.dds_._PathPoint_ import PathPoint_
        from unitree_sdk2py.idl.unitree_go.msg.dds_._TimeSpec_ import TimeSpec_
    except ModuleNotFoundError:
        pytest.skip("official Unitree SDK is not installed in this environment")

    message = SportModeState_(
        TimeSpec_(1, 2),
        0,
        IMUState_(
            (1.0, 0.0, 0.0, 0.0),
            (0.01, 0.0, 0.0),
            (0.0, 0.0, 9.81),
            (0.0, 0.1, 0.2),
            20,
        ),
        5,
        0.0,
        0,
        0.0,
        (0.0, 0.0, 0.0),
        0.35,
        (0.01, 0.0, 0.0),
        0.01,
        (0.0, 0.0, 0.0, 0.0),
        (0, 0, 0, 0),
        (0.0,) * 12,
        (0.0,) * 12,
        (PathPoint_(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),) * 10,
    )
    serialized = message.serialize(use_version_2=False)
    assert _decode_payload(serialized, SportModeState_).mode == 5
    assert _decode_payload(serialized[4:], SportModeState_).imu_state.temperature == 20
