#!/usr/bin/env python3
"""Summarize a captured Go2 observability bag without joining a ROS graph.

The reader opens only rosbag2 storage. It never initializes rclpy, creates a
node, opens a socket, or publishes. Raw LowState serial values are deliberately
excluded from the report.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from validate_go2_observability_bag import BagValidationError, validate_bag


SCHEMA = "tfg.go2.static_observability_analysis.v1"
DEFAULT_CONTRACT = Path("config/lab/go2_real_adapter_contract.json")
LOW_STATE_TOPIC = "/lf/lowstate"
LOW_STATE_TOPICS = (LOW_STATE_TOPIC, "/lowstate")
SPORT_MODE_TOPIC = "/lf/sportmodestate"
SPORT_MODE_TOPICS = (SPORT_MODE_TOPIC, "/sportmodestate")
LIDAR_STATE_TOPIC = "/utlidar/lidar_state"
LIDAR_IMU_TOPIC = "/utlidar/imu"
TF_STATIC_TOPIC = "/tf_static"
ODOMETRY_TOPICS = ("/utlidar/robot_odom", "/uslam/localization/odom")
POINT_CLOUD_TOPICS = (
    "/utlidar/cloud",
    "/utlidar/cloud_base",
    "/utlidar/grid_map",
    "/utlidar/height_map",
)


class AnalysisError(RuntimeError):
    """Raised when bounded offline evidence cannot be analyzed safely."""


@dataclass(frozen=True)
class TimestampedMessage:
    timestamp_ns: int
    message: object


def _attribute(value: object, name: str, default: object = None) -> object:
    try:
        return getattr(value, name)
    except Exception:
        return default


def _sequence(value: object) -> tuple[object, ...]:
    if value is None or isinstance(value, (str, bytes, bytearray)):
        return ()
    try:
        return tuple(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ()


def _finite(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _integer(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number


def _round(value: float) -> float:
    return round(value, 6)


def _scalar_stats(values: Iterable[object]) -> dict[str, object]:
    finite = [number for value in values if (number := _finite(value)) is not None]
    if not finite:
        return {"sample_count": 0, "min": None, "max": None, "mean": None}
    return {
        "sample_count": len(finite),
        "min": _round(min(finite)),
        "max": _round(max(finite)),
        "mean": _round(sum(finite) / len(finite)),
    }


def _vector_stats(vectors: Iterable[object], width: int) -> dict[str, object]:
    rows: list[tuple[float, ...]] = []
    for vector in vectors:
        values = _sequence(vector)
        if len(values) < width:
            continue
        row = tuple(_finite(value) for value in values[:width])
        if any(value is None for value in row):
            continue
        rows.append(tuple(value for value in row if value is not None))
    if not rows:
        return {
            "sample_count": 0,
            "min": [None] * width,
            "max": [None] * width,
            "mean": [None] * width,
        }
    columns = tuple(zip(*rows))
    return {
        "sample_count": len(rows),
        "min": [_round(min(column)) for column in columns],
        "max": [_round(max(column)) for column in columns],
        "mean": [_round(sum(column) / len(column)) for column in columns],
    }


def _integer_set(values: Iterable[object]) -> list[int]:
    return sorted(
        {number for value in values if (number := _integer(value)) is not None}
    )


def _string_set(values: Iterable[object]) -> list[str]:
    return sorted({str(value) for value in values if value not in (None, "")})


def _timing(samples: Sequence[TimestampedMessage]) -> dict[str, object]:
    if not samples:
        return {
            "timestamp_count": 0,
            "span_s": None,
            "sample_rate_hz": None,
        }
    timestamps = [sample.timestamp_ns for sample in samples]
    span_s = (max(timestamps) - min(timestamps)) / 1_000_000_000
    rate = (
        (len(timestamps) - 1) / span_s if len(timestamps) > 1 and span_s > 0 else None
    )
    return {
        "timestamp_count": len(timestamps),
        "span_s": _round(span_s),
        "sample_rate_hz": None if rate is None else _round(rate),
        "monotonic_non_decreasing": all(
            current >= previous for previous, current in zip(timestamps, timestamps[1:])
        ),
    }


def _nested(sample: TimestampedMessage, parent: str, child: str) -> object:
    return _attribute(_attribute(sample.message, parent), child)


def summarize_low_state(
    samples: Sequence[TimestampedMessage],
) -> dict[str, object]:
    if not samples:
        raise AnalysisError("LowState samples are required")
    ordered_samples = sorted(samples, key=lambda sample: sample.timestamp_ns)
    messages = [sample.message for sample in ordered_samples]
    serials = [_sequence(_attribute(message, "sn")) for message in messages]
    versions = sorted(
        {
            tuple(
                number
                for value in _sequence(_attribute(message, "version"))[:2]
                if (number := _integer(value)) is not None
            )
            for message in messages
        }
    )
    versions = [version for version in versions if len(version) == 2]
    serial_observed_nonzero = any(
        any((_integer(value) or 0) != 0 for value in serial[:2]) for serial in serials
    )
    version_observed_nonzero = any(
        any(value != 0 for value in version) for version in versions
    )

    bms_states = [_attribute(message, "bms_state") for message in messages]
    bms_versions = sorted(
        {
            (
                _integer(_attribute(state, "version_high")),
                _integer(_attribute(state, "version_low")),
            )
            for state in bms_states
        }
    )
    bms_versions = [list(value) for value in bms_versions if None not in value]
    cell_rows = [_sequence(_attribute(state, "cell_vol")) for state in bms_states]
    max_cell_count = max((len(row) for row in cell_rows), default=0)
    cell_stats = []
    for index in range(max_cell_count):
        values = [row[index] for row in cell_rows if index < len(row)]
        stats = _scalar_stats(values)
        cell_stats.append(
            {
                "index": index,
                "observed_nonzero": stats["max"] not in (None, 0.0),
                **stats,
            }
        )

    motors_by_message = [
        _sequence(_attribute(message, "motor_state")) for message in messages
    ]
    motor_count = max((len(motors) for motors in motors_by_message), default=0)
    motor_stats = []
    for index in range(motor_count):
        motors = [motors[index] for motors in motors_by_message if index < len(motors)]
        lost_values = [
            value
            for motor in motors
            if (value := _integer(_attribute(motor, "lost"))) is not None
        ]
        lost_first = lost_values[0] if lost_values else None
        lost_last = lost_values[-1] if lost_values else None
        motor_stats.append(
            {
                "index": index,
                "mode_set": _integer_set(_attribute(motor, "mode") for motor in motors),
                "temperature_c": _scalar_stats(
                    _attribute(motor, "temperature") for motor in motors
                ),
                "q_field": _scalar_stats(_attribute(motor, "q") for motor in motors),
                "dq_field": _scalar_stats(_attribute(motor, "dq") for motor in motors),
                "tau_est_field": _scalar_stats(
                    _attribute(motor, "tau_est") for motor in motors
                ),
                "lost_counter": {
                    "min": min(lost_values) if lost_values else None,
                    "max": max(lost_values) if lost_values else None,
                    "first": lost_first,
                    "last": lost_last,
                    "delta": (
                        lost_last - lost_first
                        if lost_first is not None and lost_last is not None
                        else None
                    ),
                    "semantics": "vendor_counter_not_instantaneous_fault",
                    "ordering": "bag_timestamp_order",
                },
            }
        )

    ticks = [
        value
        for message in messages
        if (value := _integer(_attribute(message, "tick"))) is not None
    ]
    return {
        "sample_count": len(samples),
        "timing": _timing(samples),
        "header_set": sorted(
            {
                tuple(
                    _integer(value)
                    for value in _sequence(_attribute(message, "head"))[:2]
                )
                for message in messages
            }
        ),
        "identity": {
            "raw_serial_included": False,
            "serial_observed_nonzero": serial_observed_nonzero,
            "version_set": [list(version) for version in versions],
            "version_observed_nonzero": version_observed_nonzero,
            "usable_for_robot_identity": serial_observed_nonzero
            and version_observed_nonzero,
        },
        "bms": {
            "version_set": bms_versions,
            "status_set": _integer_set(
                _attribute(state, "status") for state in bms_states
            ),
            "soc_percent": _scalar_stats(
                _attribute(state, "soc") for state in bms_states
            ),
            "current_vendor_raw": _scalar_stats(
                _attribute(state, "current") for state in bms_states
            ),
            "cycle_count": _scalar_stats(
                _attribute(state, "cycle") for state in bms_states
            ),
            "active_cell_voltage_vendor_raw": cell_stats,
            "field_units_verified": False,
        },
        "electrical": {
            "power_v_field": _scalar_stats(
                _attribute(message, "power_v") for message in messages
            ),
            "power_a_field": _scalar_stats(
                _attribute(message, "power_a") for message in messages
            ),
            "temperature_ntc1_c": _scalar_stats(
                _attribute(message, "temperature_ntc1") for message in messages
            ),
            "temperature_ntc2_c": _scalar_stats(
                _attribute(message, "temperature_ntc2") for message in messages
            ),
            "fan_frequency_vendor_raw": _vector_stats(
                (_attribute(message, "fan_frequency") for message in messages), 4
            ),
        },
        "imu": {
            "temperature_c": _scalar_stats(
                _nested(sample, "imu_state", "temperature")
                for sample in ordered_samples
            ),
            "quaternion": _vector_stats(
                (
                    _nested(sample, "imu_state", "quaternion")
                    for sample in ordered_samples
                ),
                4,
            ),
            "gyroscope": _vector_stats(
                (
                    _nested(sample, "imu_state", "gyroscope")
                    for sample in ordered_samples
                ),
                3,
            ),
            "accelerometer": _vector_stats(
                (
                    _nested(sample, "imu_state", "accelerometer")
                    for sample in ordered_samples
                ),
                3,
            ),
            "rpy": _vector_stats(
                (_nested(sample, "imu_state", "rpy") for sample in ordered_samples),
                3,
            ),
        },
        "motor_state": {
            "message_motor_count_set": sorted(
                {len(motors) for motors in motors_by_message}
            ),
            "active_motor_count_set": sorted(
                {
                    sum(
                        (_integer(_attribute(motor, "mode")) or 0) != 0
                        for motor in motors
                    )
                    for motors in motors_by_message
                }
            ),
            "active_motor_count_interpretation": (
                "Count of message slots whose vendor mode field is nonzero; "
                "not an independently validated physical motor count."
            ),
            "per_index": motor_stats,
            "lost_counter_interpretation": (
                "Nonzero values are recorded evidence only; vendor semantics and "
                "a live delta/timeout policy must be validated before diagnosis."
            ),
        },
        "contact": {
            "foot_force_vendor_raw": _vector_stats(
                (_attribute(message, "foot_force") for message in messages), 4
            ),
            "foot_force_est_vendor_raw": _vector_stats(
                (_attribute(message, "foot_force_est") for message in messages), 4
            ),
        },
        "tick": {
            "sample_count": len(ticks),
            "first": ticks[0] if ticks else None,
            "last": ticks[-1] if ticks else None,
            "delta": ticks[-1] - ticks[0] if len(ticks) > 1 else None,
            "unique_count": len(set(ticks)),
            "strictly_increasing": all(
                current > previous for previous, current in zip(ticks, ticks[1:])
            ),
            "period_units_verified": False,
            "ordering": "bag_timestamp_order",
        },
    }


def _sport_stationary(samples: Sequence[TimestampedMessage]) -> dict[str, object]:
    checks: list[bool] = []
    for sample in samples:
        message = sample.message
        velocity = [
            _finite(value) for value in _sequence(_attribute(message, "velocity"))[:3]
        ]
        yaw_speed = _finite(_attribute(message, "yaw_speed"))
        gyro = [
            _finite(value)
            for value in _sequence(_nested(sample, "imu_state", "gyroscope"))[:3]
        ]
        accel = [
            _finite(value)
            for value in _sequence(_nested(sample, "imu_state", "accelerometer"))[:3]
        ]
        if (
            len(velocity) != 3
            or len(gyro) != 3
            or len(accel) != 3
            or yaw_speed is None
            or any(value is None for value in velocity + gyro + accel)
        ):
            continue
        linear_norm = math.sqrt(
            sum(value * value for value in velocity if value is not None)
        )
        gyro_norm = math.sqrt(sum(value * value for value in gyro if value is not None))
        accel_norm = math.sqrt(
            sum(value * value for value in accel if value is not None)
        )
        checks.append(
            linear_norm <= 0.05
            and abs(yaw_speed) <= 0.10
            and gyro_norm <= 0.10
            and abs(accel_norm - 9.81) <= 0.75
        )
    fraction = sum(checks) / len(checks) if checks else None
    return {
        "evaluated_sample_count": len(checks),
        "within_threshold_fraction": None if fraction is None else _round(fraction),
        "stationary_threshold_fraction_met": (
            None if fraction is None else fraction >= 0.95
        ),
        "is_stationary": None if fraction is None else all(checks),
        "thresholds": {
            "max_linear_speed_m_s": 0.05,
            "max_abs_yaw_speed_rad_s": 0.10,
            "max_gyro_norm_rad_s": 0.10,
            "gravity_m_s2": 9.81,
            "max_abs_acceleration_from_gravity_m_s2": 0.75,
            "min_stationary_fraction": 0.95,
        },
    }


def summarize_sport_mode(
    samples: Sequence[TimestampedMessage],
) -> dict[str, object]:
    if not samples:
        raise AnalysisError("SportModeState samples are required")
    ordered_samples = sorted(samples, key=lambda sample: sample.timestamp_ns)
    messages = [sample.message for sample in ordered_samples]
    source_stamps = [
        (
            _integer(_attribute(_attribute(message, "stamp"), "sec")),
            _integer(_attribute(_attribute(message, "stamp"), "nanosec")),
        )
        for message in messages
    ]
    complete_source_stamps = [
        (sec, nanosec)
        for sec, nanosec in source_stamps
        if sec is not None and nanosec is not None and 0 <= nanosec < 1_000_000_000
    ]
    source_stamp_ns = [
        sec * 1_000_000_000 + nanosec for sec, nanosec in complete_source_stamps
    ]
    source_stamps_complete = len(complete_source_stamps) == len(source_stamps)
    source_stamps_monotonic = source_stamps_complete and all(
        current >= previous
        for previous, current in zip(source_stamp_ns, source_stamp_ns[1:])
    )
    source_stamps_all_zero = bool(complete_source_stamps) and all(
        stamp == (0, 0) for stamp in complete_source_stamps
    )
    return {
        "sample_count": len(samples),
        "timing": _timing(samples),
        "source_stamp": {
            "complete": source_stamps_complete,
            "unique_count": len(set(complete_source_stamps)),
            "all_zero": source_stamps_all_zero,
            "monotonic_non_decreasing": source_stamps_monotonic,
            "usable_for_freshness": (
                source_stamps_complete
                and source_stamps_monotonic
                and not source_stamps_all_zero
                and len(set(source_stamp_ns)) > 1
            ),
        },
        "mode_set": _integer_set(_attribute(message, "mode") for message in messages),
        "gait_type_set": _integer_set(
            _attribute(message, "gait_type") for message in messages
        ),
        "error_code_set": _integer_set(
            _attribute(message, "error_code") for message in messages
        ),
        "position_m_field": _vector_stats(
            (_attribute(message, "position") for message in messages), 3
        ),
        "velocity_m_s_field": _vector_stats(
            (_attribute(message, "velocity") for message in messages), 3
        ),
        "yaw_speed_rad_s_field": _scalar_stats(
            _attribute(message, "yaw_speed") for message in messages
        ),
        "stationary": {
            **_sport_stationary(ordered_samples),
            "evidence_scope": (
                "Captured reported fields only; not external physical-motion proof."
            ),
        },
    }


def summarize_lidar_state(
    samples: Sequence[TimestampedMessage],
) -> dict[str, object]:
    messages = [sample.message for sample in samples]
    if not messages:
        return {"sample_count": 0, "timing": _timing(samples)}
    scalar_fields = (
        "sys_rotation_speed",
        "com_rotation_speed",
        "cloud_frequency",
        "cloud_packet_loss_rate",
        "cloud_size",
        "cloud_scan_num",
        "imu_frequency",
        "imu_packet_loss_rate",
        "serial_buffer_size",
        "serial_buffer_read",
    )
    return {
        "sample_count": len(samples),
        "timing": _timing(samples),
        "firmware_version_set": _string_set(
            _attribute(message, "firmware_version") for message in messages
        ),
        "software_version_set": _string_set(
            _attribute(message, "software_version") for message in messages
        ),
        "sdk_version_set": _string_set(
            _attribute(message, "sdk_version") for message in messages
        ),
        "error_state_set": _integer_set(
            _attribute(message, "error_state") for message in messages
        ),
        "field_units_verified": False,
        "metrics": {
            field: _scalar_stats(_attribute(message, field) for message in messages)
            for field in scalar_fields
        },
        "imu_rpy": _vector_stats(
            (_attribute(message, "imu_rpy") for message in messages), 3
        ),
    }


def summarize_lidar_imu(
    samples: Sequence[TimestampedMessage],
) -> dict[str, object]:
    messages = [sample.message for sample in samples]
    return {
        "sample_count": len(samples),
        "timing": _timing(samples),
        "frame_id_set": _string_set(
            _attribute(_attribute(message, "header"), "frame_id")
            for message in messages
        ),
        "orientation": _vector_stats(
            (
                tuple(
                    _attribute(_attribute(message, "orientation"), axis)
                    for axis in ("x", "y", "z", "w")
                )
                for message in messages
            ),
            4,
        ),
        "angular_velocity": _vector_stats(
            (
                tuple(
                    _attribute(_attribute(message, "angular_velocity"), axis)
                    for axis in ("x", "y", "z")
                )
                for message in messages
            ),
            3,
        ),
        "linear_acceleration": _vector_stats(
            (
                tuple(
                    _attribute(_attribute(message, "linear_acceleration"), axis)
                    for axis in ("x", "y", "z")
                )
                for message in messages
            ),
            3,
        ),
    }


def summarize_tf_static(
    samples: Sequence[TimestampedMessage],
) -> dict[str, object]:
    pairs: set[tuple[str, str]] = set()
    transform_count = 0
    for sample in samples:
        for transform in _sequence(_attribute(sample.message, "transforms")):
            parent = str(_attribute(_attribute(transform, "header"), "frame_id") or "")
            child = str(_attribute(transform, "child_frame_id") or "")
            if parent and child:
                pairs.add((parent, child))
                transform_count += 1
    return {
        "message_count": len(samples),
        "transform_count": transform_count,
        "frame_pairs": [list(pair) for pair in sorted(pairs)],
        "contains_map_frame": any(
            parent == "map" or child == "map" for parent, child in pairs
        ),
        "contains_go2_base_frame": any(
            "base" in parent.lower() or "base" in child.lower()
            for parent, child in pairs
        ),
    }


def describe_tf_static_limitations(tf_static: dict[str, object]) -> list[str]:
    """Describe only the spatial evidence actually present in ``/tf_static``."""
    message_count = int(tf_static["message_count"])
    transform_count = int(tf_static["transform_count"])
    contains_map_frame = bool(tf_static["contains_map_frame"])
    contains_go2_base_frame = bool(tf_static["contains_go2_base_frame"])

    if message_count == 0:
        return [
            "No TF transform evidence exists in this static bag: /tf_static has "
            "zero captured messages."
        ]
    if transform_count == 0:
        return [
            "Captured /tf_static messages contain no transform entries; spatial "
            "frame evidence is absent."
        ]
    if not contains_map_frame and not contains_go2_base_frame:
        return [
            "Captured /tf_static has limited spatial scope: it contains neither a "
            "map frame nor a Go2 base frame."
        ]
    if not contains_map_frame:
        return [
            "Captured /tf_static has limited spatial scope: it contains a Go2 base "
            "frame but no map frame."
        ]
    if not contains_go2_base_frame:
        return [
            "Captured /tf_static has limited spatial scope: it contains a map frame "
            "but no Go2 base frame."
        ]
    return [
        "Captured /tf_static includes a map frame and a Go2 base frame, but does "
        "not establish localization or any map-to-robot or map-to-orbital-camera "
        "calibration."
    ]


def analyze_samples(
    samples: dict[str, Sequence[TimestampedMessage]],
    *,
    bag_report: dict[str, object],
) -> dict[str, object]:
    low_state_by_topic = {
        topic: summarize_low_state(samples[topic])
        for topic in LOW_STATE_TOPICS
        if samples.get(topic)
    }
    if not low_state_by_topic:
        raise AnalysisError("LowState samples are required")
    sport_mode_by_topic = {
        topic: summarize_sport_mode(samples[topic])
        for topic in SPORT_MODE_TOPICS
        if samples.get(topic)
    }
    if not sport_mode_by_topic:
        raise AnalysisError("SportModeState samples are required")
    selected_low_state_topic = next(
        topic for topic in LOW_STATE_TOPICS if topic in low_state_by_topic
    )
    selected_sport_mode_topic = next(
        topic for topic in SPORT_MODE_TOPICS if topic in sport_mode_by_topic
    )
    low_state = low_state_by_topic[selected_low_state_topic]
    sport_mode = sport_mode_by_topic[selected_sport_mode_topic]
    active_topics = {
        str(topic) for topic in bag_report.get("active_topics", ()) if topic
    }
    zero_message_topics = {
        str(topic) for topic in bag_report.get("zero_message_topics", ()) if topic
    }
    odometry_topics_active = sorted(active_topics.intersection(ODOMETRY_TOPICS))
    point_cloud_topics_active = sorted(active_topics.intersection(POINT_CLOUD_TOPICS))
    missing_spatial_evidence: list[str] = []
    if not odometry_topics_active:
        missing_spatial_evidence.append("No odometry sample exists in this static bag.")
    if not point_cloud_topics_active:
        missing_spatial_evidence.append(
            "No point-cloud sample exists in this static bag."
        )
    tf_static = summarize_tf_static(samples.get(TF_STATIC_TOPIC, ()))
    return {
        "schema": SCHEMA,
        "read_only": True,
        "network_access": "none",
        "ros_graph_joined": False,
        "raw_low_state_sn_included": False,
        "contains_unsanitized_metadata_strings": True,
        "public_safe": False,
        "may_authorize_hardware": False,
        "bag": bag_report,
        "selected_low_state_topic": selected_low_state_topic,
        "low_state": low_state,
        "low_state_by_topic": low_state_by_topic,
        "selected_sport_mode_topic": selected_sport_mode_topic,
        "sport_mode_state": sport_mode,
        "sport_mode_state_by_topic": sport_mode_by_topic,
        "lidar_state": summarize_lidar_state(samples.get(LIDAR_STATE_TOPIC, ())),
        "lidar_imu": summarize_lidar_imu(samples.get(LIDAR_IMU_TOPIC, ())),
        "tf_static": tf_static,
        "spatial_evidence": {
            "odometry_topics_active": odometry_topics_active,
            "point_cloud_topics_active": point_cloud_topics_active,
            "zero_message_topics": sorted(zero_message_topics),
            "map_to_robot_calibration_established": False,
            "motion_safety_inputs_ready": False,
        },
        "limitations": [
            "Historical replay does not prove current robot state or hardware presence.",
            "Zero or constant vendor fields are reported, not guessed or repaired.",
            "Motor lost fields are counters with unverified live semantics.",
            *missing_spatial_evidence,
            *describe_tf_static_limitations(tf_static),
        ],
    }


def read_bag(path: Path) -> dict[str, list[TimestampedMessage]]:
    try:
        import rosbag2_py
        from rclpy.serialization import deserialize_message
        from rosidl_runtime_py.utilities import get_message
    except ImportError as exc:
        raise AnalysisError(
            "ROS 2 Python bag dependencies are unavailable; source ROS and Unitree overlays"
        ) from exc

    reader = rosbag2_py.SequentialReader()
    try:
        reader.open(
            rosbag2_py.StorageOptions(uri=str(path), storage_id="sqlite3"),
            rosbag2_py.ConverterOptions("", ""),
        )
        topic_types = {
            item.name: item.type for item in reader.get_all_topics_and_types()
        }
        message_types = {
            topic: get_message(topic_types[topic])
            for topic in (
                *LOW_STATE_TOPICS,
                *SPORT_MODE_TOPICS,
                LIDAR_STATE_TOPIC,
                LIDAR_IMU_TOPIC,
                TF_STATIC_TOPIC,
            )
            if topic in topic_types
        }
        samples = {topic: [] for topic in message_types}
        while reader.has_next():
            topic, raw, timestamp_ns = reader.read_next()
            message_type = message_types.get(topic)
            if message_type is None:
                continue
            samples[topic].append(
                TimestampedMessage(
                    timestamp_ns=int(timestamp_ns),
                    message=deserialize_message(raw, message_type),
                )
            )
        return samples
    except Exception as exc:
        raise AnalysisError(f"unable to read typed rosbag2 evidence: {exc}") from exc


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Offline, non-actuating summary of a typed Go2 observability bag"
    )
    parser.add_argument("bag", type=Path)
    parser.add_argument("--contract", type=Path, default=DEFAULT_CONTRACT)
    parser.add_argument("--output", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    bag = args.bag.expanduser().resolve()
    contract = args.contract.expanduser().resolve()
    try:
        bag_report = validate_bag(bag, contract)
        report = analyze_samples(read_bag(bag), bag_report=bag_report)
    except (AnalysisError, BagValidationError, OSError, ValueError) as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    rendered = json.dumps(report, ensure_ascii=True, indent=2, sort_keys=True) + "\n"
    if args.output is not None:
        output = args.output.expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_suffix(output.suffix + ".tmp")
        temporary.write_text(rendered, encoding="utf-8")
        temporary.replace(output)
    print(rendered, end="")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
