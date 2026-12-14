"""Focused tests for the bounded Go2 rosbag observability analyzer."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

import analyze_go2_observability_bag as analyzer
from analyze_go2_observability_bag import (
    AnalysisError,
    TimestampedMessage,
    analyze_samples,
    summarize_low_state,
    summarize_sport_mode,
)


def _vector(**values):
    return SimpleNamespace(**values)


def _low_state(
    *,
    tick: int,
    soc: int = 12,
    lost: tuple[int, int] = (2, 0),
) -> SimpleNamespace:
    motors = [
        SimpleNamespace(
            mode=1,
            temperature=31 + index,
            q=0.1 + index,
            dq=0.01 + index,
            tau_est=0.2 + index,
            lost=lost[index],
        )
        for index in range(2)
    ]
    return SimpleNamespace(
        head=(254, 239),
        sn=(4_000_000_001, 4_000_000_002),
        version=(1, 7),
        bms_state=SimpleNamespace(
            version_high=1,
            version_low=18,
            status=0,
            soc=soc,
            current=-100,
            cycle=9,
            cell_vol=(3000, 3001, 0),
        ),
        power_v=24.0,
        power_a=1.5,
        temperature_ntc1=40,
        temperature_ntc2=39,
        fan_frequency=(0, 0, 0, 0),
        imu_state=SimpleNamespace(
            temperature=45,
            quaternion=(1.0, 0.0, 0.0, 0.0),
            gyroscope=(0.01, 0.0, 0.0),
            accelerometer=(0.0, 0.0, 9.81),
            rpy=(0.0, 0.0, 0.0),
        ),
        motor_state=motors,
        foot_force=(10, 11, 12, 13),
        foot_force_est=(9, 10, 11, 12),
        tick=tick,
    )


def _sport_mode(*, stamp=(0, 0), velocity=(0.0, 0.0, 0.0)) -> SimpleNamespace:
    return SimpleNamespace(
        stamp=SimpleNamespace(sec=stamp[0], nanosec=stamp[1]),
        mode=5,
        gait_type=0,
        error_code=0,
        position=(0.0, 0.0, 0.0),
        velocity=velocity,
        yaw_speed=0.0,
        imu_state=SimpleNamespace(
            gyroscope=(0.01, 0.0, 0.0),
            accelerometer=(0.0, 0.0, 9.81),
        ),
    )


def _samples(*messages: object, start_ns: int = 1_000_000_000):
    return [
        TimestampedMessage(start_ns + index * 100_000_000, message)
        for index, message in enumerate(messages)
    ]


def test_low_state_summary_is_aggregate_and_redacts_serial() -> None:
    summary = summarize_low_state(
        _samples(
            _low_state(tick=100, soc=12, lost=(2, 0)),
            _low_state(tick=200, soc=10, lost=(5, 0)),
        )
    )

    assert summary["sample_count"] == 2
    assert summary["timing"]["sample_rate_hz"] == 10.0
    assert summary["identity"] == {
        "raw_serial_included": False,
        "serial_observed_nonzero": True,
        "version_set": [[1, 7]],
        "version_observed_nonzero": True,
        "usable_for_robot_identity": True,
    }
    rendered = json.dumps(summary)
    assert "4000000001" not in rendered
    assert "4000000002" not in rendered
    assert summary["bms"]["soc_percent"] == {
        "sample_count": 2,
        "min": 10.0,
        "max": 12.0,
        "mean": 11.0,
    }
    assert summary["motor_state"]["active_motor_count_set"] == [2]
    assert summary["motor_state"]["per_index"][0]["lost_counter"]["delta"] == 3
    assert summary["tick"]["strictly_increasing"] is True


def test_sport_mode_summary_reports_zero_source_stamp_and_stationary_state() -> None:
    summary = summarize_sport_mode(
        _samples(_sport_mode(), _sport_mode(), start_ns=2_000_000_000)
    )

    assert summary["source_stamp"] == {
        "complete": True,
        "unique_count": 1,
        "all_zero": True,
        "monotonic_non_decreasing": True,
        "usable_for_freshness": False,
    }
    assert summary["mode_set"] == [5]
    assert summary["error_code_set"] == [0]
    assert summary["stationary"]["is_stationary"] is True


def test_sport_mode_does_not_treat_partial_or_invalid_evidence_as_stationary() -> None:
    messages = [_sport_mode() for _ in range(19)]
    messages.append(_sport_mode(velocity=(0.2, 0.0, 0.0)))
    summary = summarize_sport_mode(_samples(*messages))

    assert summary["stationary"]["within_threshold_fraction"] == 0.95
    assert summary["stationary"]["stationary_threshold_fraction_met"] is True
    assert summary["stationary"]["is_stationary"] is False

    invalid_stamp = summarize_sport_mode(_samples(_sport_mode(stamp=(None, None))))
    assert invalid_stamp["source_stamp"]["complete"] is False
    assert invalid_stamp["source_stamp"]["all_zero"] is False
    assert invalid_stamp["source_stamp"]["usable_for_freshness"] is False


def test_low_state_uses_bag_timestamp_order_and_preserves_zero_cells() -> None:
    later = TimestampedMessage(2_000_000_000, _low_state(tick=200))
    earlier = TimestampedMessage(1_000_000_000, _low_state(tick=100))

    summary = summarize_low_state([later, earlier])

    assert summary["timing"]["monotonic_non_decreasing"] is False
    assert summary["tick"]["first"] == 100
    assert summary["tick"]["last"] == 200
    assert summary["tick"]["ordering"] == "bag_timestamp_order"
    assert summary["bms"]["active_cell_voltage_vendor_raw"][-1] == {
        "index": 2,
        "observed_nonzero": False,
        "sample_count": 2,
        "min": 0.0,
        "max": 0.0,
        "mean": 0.0,
    }


def test_full_analysis_preserves_non_actuating_boundaries() -> None:
    lidar_state = SimpleNamespace(
        firmware_version="1.2.3",
        software_version="1.0.0.38",
        sdk_version="1.0.9",
        error_state=0,
        sys_rotation_speed=10.0,
        com_rotation_speed=10.0,
        cloud_frequency=0.0,
        cloud_packet_loss_rate=0.0,
        cloud_size=0,
        cloud_scan_num=0,
        imu_frequency=250.0,
        imu_packet_loss_rate=0.0,
        serial_buffer_size=100,
        serial_buffer_read=50,
        imu_rpy=(0.0, 0.0, 0.0),
    )
    lidar_imu = SimpleNamespace(
        header=SimpleNamespace(frame_id="utlidar_imu"),
        orientation=_vector(x=0.0, y=0.0, z=0.0, w=1.0),
        angular_velocity=_vector(x=0.0, y=0.0, z=0.0),
        linear_acceleration=_vector(x=0.0, y=0.0, z=-9.81),
    )
    transform = SimpleNamespace(
        header=SimpleNamespace(frame_id="orbital_link"),
        child_frame_id="orbital_color_frame",
    )
    report = analyze_samples(
        {
            analyzer.LOW_STATE_TOPIC: _samples(_low_state(tick=100)),
            analyzer.SPORT_MODE_TOPIC: _samples(_sport_mode()),
            analyzer.LIDAR_STATE_TOPIC: _samples(lidar_state),
            analyzer.LIDAR_IMU_TOPIC: _samples(lidar_imu),
            analyzer.TF_STATIC_TOPIC: _samples(
                SimpleNamespace(transforms=(transform,))
            ),
        },
        bag_report={
            "safe_for_isolated_replay": True,
            "active_topics": ["/utlidar/robot_odom", "/utlidar/cloud_base"],
            "zero_message_topics": ["/utlidar/robot_pose"],
        },
    )

    assert report["read_only"] is True
    assert report["network_access"] == "none"
    assert report["ros_graph_joined"] is False
    assert report["may_authorize_hardware"] is False
    assert report["raw_low_state_sn_included"] is False
    assert report["contains_unsanitized_metadata_strings"] is True
    assert report["public_safe"] is False
    assert report["selected_low_state_topic"] == analyzer.LOW_STATE_TOPIC
    assert list(report["low_state_by_topic"]) == [analyzer.LOW_STATE_TOPIC]
    assert report["selected_sport_mode_topic"] == analyzer.SPORT_MODE_TOPIC
    assert report["lidar_state"]["firmware_version_set"] == ["1.2.3"]
    assert report["lidar_imu"]["frame_id_set"] == ["utlidar_imu"]
    assert report["tf_static"]["contains_map_frame"] is False
    assert report["tf_static"]["contains_go2_base_frame"] is False
    assert report["spatial_evidence"] == {
        "odometry_topics_active": ["/utlidar/robot_odom"],
        "point_cloud_topics_active": ["/utlidar/cloud_base"],
        "zero_message_topics": ["/utlidar/robot_pose"],
        "map_to_robot_calibration_established": False,
        "motion_safety_inputs_ready": False,
    }
    assert all(
        "No odometry" not in limitation and "No point-cloud" not in limitation
        for limitation in report["limitations"]
    )
    assert report["limitations"][-1] == (
        "Captured /tf_static has limited spatial scope: it contains neither a map "
        "frame nor a Go2 base frame."
    )


@pytest.mark.parametrize(
    ("tf_static_samples", "expected_limitation"),
    [
        (
            (),
            "No TF transform evidence exists in this static bag: /tf_static has "
            "zero captured messages.",
        ),
        (
            _samples(SimpleNamespace(transforms=())),
            "Captured /tf_static messages contain no transform entries; spatial "
            "frame evidence is absent.",
        ),
        (
            _samples(
                SimpleNamespace(
                    transforms=(
                        SimpleNamespace(
                            header=SimpleNamespace(frame_id="orbital_link"),
                            child_frame_id="orbital_color_frame",
                        ),
                    )
                )
            ),
            "Captured /tf_static has limited spatial scope: it contains neither a "
            "map frame nor a Go2 base frame.",
        ),
        (
            _samples(
                SimpleNamespace(
                    transforms=(
                        SimpleNamespace(
                            header=SimpleNamespace(frame_id="map"),
                            child_frame_id="camera_link",
                        ),
                    )
                )
            ),
            "Captured /tf_static has limited spatial scope: it contains a map frame "
            "but no Go2 base frame.",
        ),
        (
            _samples(
                SimpleNamespace(
                    transforms=(
                        SimpleNamespace(
                            header=SimpleNamespace(frame_id="odom"),
                            child_frame_id="base_link",
                        ),
                    )
                )
            ),
            "Captured /tf_static has limited spatial scope: it contains a Go2 base "
            "frame but no map frame.",
        ),
        (
            _samples(
                SimpleNamespace(
                    transforms=(
                        SimpleNamespace(
                            header=SimpleNamespace(frame_id="map"),
                            child_frame_id="base_link",
                        ),
                    )
                )
            ),
            (
                "Captured /tf_static includes a map frame and a Go2 base frame, but "
                "does not establish localization or any map-to-robot or "
                "map-to-orbital-camera calibration."
            ),
        ),
    ],
)
def test_tf_static_limitations_follow_captured_evidence(
    tf_static_samples, expected_limitation
) -> None:
    report = analyze_samples(
        {
            analyzer.LOW_STATE_TOPIC: _samples(_low_state(tick=1)),
            analyzer.SPORT_MODE_TOPIC: _samples(_sport_mode()),
            analyzer.TF_STATIC_TOPIC: tf_static_samples,
        },
        bag_report={},
    )

    assert report["limitations"][-1] == expected_limitation


def test_required_state_channels_cannot_be_silently_omitted() -> None:
    with pytest.raises(AnalysisError, match="LowState"):
        analyze_samples({}, bag_report={})
    with pytest.raises(AnalysisError, match="SportModeState"):
        analyze_samples(
            {analyzer.LOW_STATE_TOPIC: _samples(_low_state(tick=1))},
            bag_report={},
        )


def test_unprefixed_vendor_state_aliases_are_analyzed_when_lf_topics_are_absent() -> (
    None
):
    report = analyze_samples(
        {
            "/lowstate": _samples(_low_state(tick=1)),
            "/sportmodestate": _samples(_sport_mode()),
        },
        bag_report={},
    )

    assert report["selected_low_state_topic"] == "/lowstate"
    assert list(report["low_state_by_topic"]) == ["/lowstate"]
    assert report["selected_sport_mode_topic"] == "/sportmodestate"


def test_cli_writes_atomic_report_without_ros_runtime(
    tmp_path, monkeypatch, capsys
) -> None:
    bag = tmp_path / "bag"
    bag.mkdir()
    output = tmp_path / "report.json"
    samples = {
        analyzer.LOW_STATE_TOPIC: _samples(_low_state(tick=1)),
        analyzer.SPORT_MODE_TOPIC: _samples(_sport_mode()),
    }
    monkeypatch.setattr(
        analyzer,
        "validate_bag",
        lambda _bag, _contract: {"safe_for_isolated_replay": True},
    )
    monkeypatch.setattr(analyzer, "read_bag", lambda _bag: samples)

    assert analyzer.main([str(bag), "--output", str(output)]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    stdout_report = json.loads(capsys.readouterr().out)
    assert report == stdout_report
    assert report["network_access"] == "none"
    assert not output.with_suffix(".json.tmp").exists()


def test_wrapper_is_explicitly_non_actuating() -> None:
    source = (
        Path(__file__).parents[1] / "scripts" / "analyze_go2_offline_capture.sh"
    ).read_text(encoding="utf-8")
    assert "TFG_GO2_REAL_MOTION_ENABLE" in source
    assert "TFG_GO2_ALLOW_SUPERVISED_PUBLISH" in source
    assert "ros2 bag play" not in source
    assert "rclpy" in source
    assert "ROS_LOCALHOST_ONLY=1" in source
    assert "ROS_DOMAIN_ID=231" in source
    assert "unset CYCLONEDDS_URI" in source
    assert "TFG_UNITREE_ROS2_SETUP" not in source


def test_wrapper_rejects_any_real_enable_flag_before_loading_ros(tmp_path) -> None:
    script = Path(__file__).parents[1] / "scripts" / "analyze_go2_offline_capture.sh"
    completed = subprocess.run(
        ["bash", str(script), str(tmp_path)],
        capture_output=True,
        check=False,
        env={"PATH": "/usr/bin:/bin", "TFG_GO2_REAL_MOTION_ENABLE": "1"},
        text=True,
    )

    assert completed.returncode == 2
    assert "exige TFG_GO2_REAL_MOTION_ENABLE=0/false/off" in completed.stderr
