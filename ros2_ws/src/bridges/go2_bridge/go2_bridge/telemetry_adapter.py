"""Pure, fail-closed adaptation of Unitree telemetry into TFG observations.

The generated ROS messages are deliberately duck-typed here.  This keeps the
validation layer importable on development hosts without ROS or Unitree SDK2
and lets the runtime tolerate message definitions that omit optional fields.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


NANOSECONDS_PER_SECOND = 1_000_000_000
UINT32_MAX = (1 << 32) - 1
MOTION_READY_SPORT_MODES = frozenset({0, 1, 3})
SPORT_MODE_NAMES = {
    0: "idle",
    1: "balance_stand",
    2: "pose",
    3: "locomotion",
    4: "reserved",
    5: "lie_down",
    6: "joint_lock",
    7: "damping",
    8: "recovery_stand",
    9: "reserved",
    10: "sit",
    11: "front_flip",
    12: "front_jump",
    13: "front_pounce",
}


def _attribute(value: object, name: str) -> object | None:
    try:
        return getattr(value, name)
    except (AttributeError, TypeError):
        return None


def _finite_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) else None


def _integer(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    parsed = _finite_float(value)
    if parsed is None or not parsed.is_integer():
        return None
    return int(parsed)


def _sequence(value: object) -> Sequence[Any] | None:
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return value
    return None


def _text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    return normalized or None


def _unique(reasons: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(reasons))


def _stamp_container(message: object) -> object | None:
    header = _attribute(message, "header")
    header_stamp = _attribute(header, "stamp")
    if header_stamp is not None:
        return header_stamp
    return _attribute(message, "stamp")


def extract_source_stamp_ns(message: object) -> tuple[int | None, str]:
    """Extract ROS/Unitree ``sec`` + ``nanosec`` stamps without SDK imports."""

    stamp = _stamp_container(message)
    if stamp is None:
        return None, "missing"
    seconds = _integer(_attribute(stamp, "sec"))
    nanoseconds = _integer(_attribute(stamp, "nanosec"))
    if seconds is None or nanoseconds is None:
        # Some DDS bindings expose the native timespec names.
        seconds = _integer(_attribute(stamp, "tv_sec"))
        nanoseconds = _integer(_attribute(stamp, "tv_nsec"))
    if seconds is None or nanoseconds is None:
        return None, "invalid"
    if seconds < 0 or not 0 <= nanoseconds < NANOSECONDS_PER_SECOND:
        return None, "invalid"
    value = seconds * NANOSECONDS_PER_SECOND + nanoseconds
    if value == 0:
        return None, "unset"
    return value, "present"


@dataclass(frozen=True)
class TimingMetadata:
    source_stamp_ns: int | None
    received_stamp_ns: int | None
    source_age_s_at_receive: float | None
    source_freshness: str
    source_clock: str

    def to_payload(self) -> dict[str, object]:
        return {
            "source_stamp_ns": self.source_stamp_ns,
            "received_stamp_ns": self.received_stamp_ns,
            "source_age_s_at_receive": self.source_age_s_at_receive,
            "source_freshness": self.source_freshness,
            "source_clock": self.source_clock,
            "receive_clock": "ros_clock",
        }


def _timestamp_timing(
    message: object,
    *,
    received_stamp_ns: int | None,
    max_source_age_s: float,
    future_tolerance_s: float,
    compare_to_receive_clock: bool = True,
    source_clock: str = "message_stamp",
) -> TimingMetadata:
    source_stamp_ns, stamp_status = extract_source_stamp_ns(message)
    if source_stamp_ns is None:
        return TimingMetadata(
            source_stamp_ns=None,
            received_stamp_ns=received_stamp_ns,
            source_age_s_at_receive=None,
            source_freshness=stamp_status,
            source_clock=source_clock,
        )
    if not compare_to_receive_clock:
        return TimingMetadata(
            source_stamp_ns=source_stamp_ns,
            received_stamp_ns=received_stamp_ns,
            source_age_s_at_receive=None,
            source_freshness="present",
            source_clock=source_clock,
        )
    if received_stamp_ns is None:
        return TimingMetadata(
            source_stamp_ns=source_stamp_ns,
            received_stamp_ns=None,
            source_age_s_at_receive=None,
            source_freshness="not_evaluated",
            source_clock=source_clock,
        )
    age_s = (received_stamp_ns - source_stamp_ns) / NANOSECONDS_PER_SECOND
    if age_s < -future_tolerance_s:
        freshness = "future"
    elif age_s > max_source_age_s:
        freshness = "stale"
    else:
        freshness = "fresh"
    return TimingMetadata(
        source_stamp_ns=source_stamp_ns,
        received_stamp_ns=received_stamp_ns,
        source_age_s_at_receive=age_s,
        source_freshness=freshness,
        source_clock=source_clock,
    )


def _timing_fault(timing: TimingMetadata) -> str | None:
    if timing.source_freshness in {"fresh", "not_evaluated", "present"}:
        return None
    return f"source_stamp_{timing.source_freshness}"


@dataclass(frozen=True)
class HealthTelemetry:
    battery_soc: float | None
    motor_temp_c: float | None
    motor_temperatures_c: tuple[float, ...]
    fault: bool
    fault_reasons: tuple[str, ...]
    source_tick: int | None
    received_stamp_ns: int | None

    def to_payload(self) -> dict[str, object]:
        return {
            "schema": "tfg.go2.health.v1",
            "source": "unitree_go/msg/LowState",
            "battery_soc": self.battery_soc,
            "motor_temp_c": self.motor_temp_c,
            "motor_temperatures_c": list(self.motor_temperatures_c),
            "fault": self.fault,
            "fault_reasons": list(self.fault_reasons),
            "source_tick": self.source_tick,
            "units": {
                "battery_soc": "ratio_0_to_1",
                "motor_temp_c": "degree_celsius",
                "motor_temperatures_c": "degree_celsius",
                "source_tick": "vendor_tick_unknown_period",
            },
            "frame": {
                "frame_id": None,
                "semantics": "robot_internal_non_spatial_state",
            },
            "timing": {
                "source_stamp_ns": None,
                "source_tick": self.source_tick,
                "source_clock": "unitree_lowstate_tick_unknown_period",
                "received_stamp_ns": self.received_stamp_ns,
                "receive_clock": "ros_clock",
            },
        }


@dataclass(frozen=True)
class MotionModeTelemetry:
    mode: str | None
    sport_mode: int | None
    sport_mode_name: str | None
    gait_type: int | None
    error_code: int | None
    fault: bool
    fault_reasons: tuple[str, ...]
    timing: TimingMetadata

    def to_payload(self) -> dict[str, object]:
        return {
            "schema": "tfg.go2.motion-mode.v1",
            "source": "unitree_go/msg/SportModeState",
            "mode": self.mode,
            "sport_mode": self.sport_mode,
            "sport_mode_name": self.sport_mode_name,
            "gait_type": self.gait_type,
            "error_code": self.error_code,
            "fault": self.fault,
            "fault_reasons": list(self.fault_reasons),
            "units": {
                "sport_mode": "unitree_sport_mode_enum",
                "gait_type": "unitree_gait_type_enum",
                "error_code": "unitree_error_code",
            },
            "frame": {
                "frame_id": None,
                "semantics": "robot_internal_non_spatial_state",
            },
            "timing": self.timing.to_payload(),
        }


@dataclass(frozen=True)
class OdometrySample:
    source_stamp_ns: int
    frame_id: str
    child_frame_id: str
    x_m: float
    y_m: float
    quaternion_xyzw: tuple[float, float, float, float]
    yaw_rad: float
    linear_x_m_s: float
    linear_y_m_s: float
    angular_z_rad_s: float
    pose_covariance_diagonal: tuple[float, float, float, float, float, float]
    twist_covariance_diagonal: tuple[float, float, float, float, float, float]

    def to_payload(self) -> dict[str, object]:
        return {
            "source_stamp_ns": self.source_stamp_ns,
            "frame_id": self.frame_id,
            "child_frame_id": self.child_frame_id,
            "x_m": self.x_m,
            "y_m": self.y_m,
            "quaternion_xyzw": list(self.quaternion_xyzw),
            "yaw_rad": self.yaw_rad,
            "linear_x_m_s": self.linear_x_m_s,
            "linear_y_m_s": self.linear_y_m_s,
            "angular_z_rad_s": self.angular_z_rad_s,
            "pose_covariance_diagonal": list(self.pose_covariance_diagonal),
            "twist_covariance_diagonal": list(self.twist_covariance_diagonal),
        }


@dataclass(frozen=True)
class SpatialValidation:
    valid: bool
    reasons: tuple[str, ...]
    frame_id: str | None
    child_frame_id: str | None
    timing: TimingMetadata
    units: dict[str, str]
    odometry_sample: OdometrySample | None = None


def _required_float(value: object, field_name: str) -> float:
    parsed = _finite_float(value)
    if parsed is None:
        raise ValueError(f"{field_name}_invalid")
    return parsed


def _covariance_diagonal(container: object, field_name: str) -> tuple[float, ...]:
    covariance = _sequence(_attribute(container, "covariance"))
    if covariance is None or len(covariance) != 36:
        raise ValueError(f"{field_name}_covariance_invalid")
    diagonal = tuple(
        _required_float(covariance[index], f"{field_name}_covariance")
        for index in (0, 7, 14, 21, 28, 35)
    )
    if len(diagonal) != 6:
        raise ValueError(f"{field_name}_covariance_invalid")
    return diagonal


def extract_normalized_odometry_sample(message: object) -> OdometrySample:
    source_stamp_ns, source_status = extract_source_stamp_ns(message)
    if source_stamp_ns is None:
        raise ValueError(f"source_stamp_{source_status}")

    header = _attribute(message, "header")
    frame_id = _text(_attribute(header, "frame_id"))
    child_frame_id = _text(_attribute(message, "child_frame_id"))
    if frame_id is None:
        raise ValueError("frame_id_missing")
    if child_frame_id is None:
        raise ValueError("child_frame_id_missing")
    if child_frame_id == frame_id:
        raise ValueError("frames_not_distinct")

    pose = _attribute(_attribute(message, "pose"), "pose")
    position = _attribute(pose, "position")
    orientation = _attribute(pose, "orientation")
    twist = _attribute(_attribute(message, "twist"), "twist")
    linear = _attribute(twist, "linear")
    angular = _attribute(twist, "angular")

    quaternion_xyzw = tuple(
        _required_float(_attribute(orientation, axis), "orientation")
        for axis in ("x", "y", "z", "w")
    )
    norm = math.sqrt(sum(component**2 for component in quaternion_xyzw))
    if not 0.99 <= norm <= 1.01:
        raise ValueError("orientation_not_normalized")

    yaw_rad = math.atan2(
        2.0
        * (
            quaternion_xyzw[3] * quaternion_xyzw[2]
            + quaternion_xyzw[0] * quaternion_xyzw[1]
        ),
        1.0
        - 2.0
        * (
            quaternion_xyzw[1] * quaternion_xyzw[1]
            + quaternion_xyzw[2] * quaternion_xyzw[2]
        ),
    )

    return OdometrySample(
        source_stamp_ns=source_stamp_ns,
        frame_id=frame_id,
        child_frame_id=child_frame_id,
        x_m=_required_float(_attribute(position, "x"), "x_m"),
        y_m=_required_float(_attribute(position, "y"), "y_m"),
        quaternion_xyzw=quaternion_xyzw,
        yaw_rad=yaw_rad,
        linear_x_m_s=_required_float(_attribute(linear, "x"), "linear_x_m_s"),
        linear_y_m_s=_required_float(_attribute(linear, "y"), "linear_y_m_s"),
        angular_z_rad_s=_required_float(_attribute(angular, "z"), "angular_z_rad_s"),
        pose_covariance_diagonal=_covariance_diagonal(
            _attribute(message, "pose"), "pose"
        ),
        twist_covariance_diagonal=_covariance_diagonal(
            _attribute(message, "twist"), "twist"
        ),
    )


class UnitreeTelemetryAdapter:
    """Validate generated Unitree and ROS messages at the read-only boundary."""

    def __init__(
        self,
        *,
        required_motor_count: int = 12,
        odom_source_max_age_s: float = 0.5,
        cloud_source_max_age_s: float = 1.0,
        sport_source_max_age_s: float = 2.0,
        future_tolerance_s: float = 0.1,
    ) -> None:
        if required_motor_count < 1:
            raise ValueError("required_motor_count must be positive")
        for name, value in {
            "odom_source_max_age_s": odom_source_max_age_s,
            "cloud_source_max_age_s": cloud_source_max_age_s,
            "sport_source_max_age_s": sport_source_max_age_s,
            "future_tolerance_s": future_tolerance_s,
        }.items():
            if not math.isfinite(value) or value < 0.0:
                raise ValueError(f"{name} must be finite and non-negative")
        self.required_motor_count = int(required_motor_count)
        self.odom_source_max_age_s = float(odom_source_max_age_s)
        self.cloud_source_max_age_s = float(cloud_source_max_age_s)
        self.sport_source_max_age_s = float(sport_source_max_age_s)
        self.future_tolerance_s = float(future_tolerance_s)

    def adapt_low_state(
        self, message: object, *, received_stamp_ns: int | None = None
    ) -> HealthTelemetry:
        reasons: list[str] = []
        battery_soc: float | None = None

        bms_state = _attribute(message, "bms_state")
        if bms_state is None:
            reasons.append("bms_state_missing")
        else:
            raw_soc = _finite_float(_attribute(bms_state, "soc"))
            if raw_soc is None or not 0.0 <= raw_soc <= 100.0:
                reasons.append("battery_soc_invalid")
            else:
                battery_soc = raw_soc / 100.0

            bms_status = _integer(_attribute(bms_state, "status"))
            if bms_status is None or not 0 <= bms_status <= 255:
                reasons.append("bms_status_invalid")
            elif bms_status != 0:
                reasons.append("bms_status_nonzero")

        temperatures: list[float] = []
        motors = _sequence(_attribute(message, "motor_state"))
        if motors is None or len(motors) < self.required_motor_count:
            reasons.append("motor_state_incomplete")
        else:
            for index, motor in enumerate(motors[: self.required_motor_count]):
                temperature = _finite_float(_attribute(motor, "temperature"))
                if temperature is None or not -40.0 <= temperature <= 150.0:
                    reasons.append(f"motor_{index}_temperature_invalid")
                else:
                    temperatures.append(temperature)

                lost = _integer(_attribute(motor, "lost"))
                if lost is None or not 0 <= lost <= UINT32_MAX:
                    reasons.append(f"motor_{index}_lost_invalid")
                elif lost != 0:
                    reasons.append(f"motor_{index}_communication_lost")

        tick = _integer(_attribute(message, "tick"))
        if tick is None or not 0 <= tick <= UINT32_MAX:
            tick = None
            reasons.append("source_tick_invalid")

        fault_reasons = _unique(reasons)
        return HealthTelemetry(
            battery_soc=battery_soc,
            motor_temp_c=max(temperatures) if temperatures else None,
            motor_temperatures_c=tuple(temperatures),
            fault=bool(fault_reasons),
            fault_reasons=fault_reasons,
            source_tick=tick,
            received_stamp_ns=received_stamp_ns,
        )

    def adapt_sport_mode_state(
        self, message: object, *, received_stamp_ns: int | None = None
    ) -> MotionModeTelemetry:
        reasons: list[str] = []
        sport_mode = _integer(_attribute(message, "mode"))
        error_code = _integer(_attribute(message, "error_code"))
        gait_type = _integer(_attribute(message, "gait_type"))
        timing = _timestamp_timing(
            message,
            received_stamp_ns=received_stamp_ns,
            max_source_age_s=self.sport_source_max_age_s,
            future_tolerance_s=self.future_tolerance_s,
            compare_to_receive_clock=False,
            source_clock="unitree_timespec_unknown_epoch",
        )

        if sport_mode is None or sport_mode not in SPORT_MODE_NAMES:
            reasons.append("sport_mode_invalid")
        elif sport_mode not in MOTION_READY_SPORT_MODES:
            reasons.append("sport_mode_not_motion_ready")

        if error_code is None or not 0 <= error_code <= UINT32_MAX:
            reasons.append("sport_error_code_invalid")
        elif error_code != 0:
            reasons.append("sport_error_code_nonzero")

        if gait_type is None or not 0 <= gait_type <= 255:
            gait_type = None
            reasons.append("gait_type_invalid")

        timing_reason = _timing_fault(timing)
        if timing_reason:
            reasons.append(timing_reason)

        fault_reasons = _unique(reasons)
        return MotionModeTelemetry(
            # Canonical value required by MotionModeGate; raw vendor state remains
            # alongside it so the transformation is explicit and auditable.
            mode="ai" if not fault_reasons else None,
            sport_mode=sport_mode,
            sport_mode_name=SPORT_MODE_NAMES.get(sport_mode),
            gait_type=gait_type,
            error_code=error_code,
            fault=bool(fault_reasons),
            fault_reasons=fault_reasons,
            timing=timing,
        )

    def validate_odometry(
        self, message: object, *, received_stamp_ns: int | None = None
    ) -> SpatialValidation:
        reasons: list[str] = []
        header = _attribute(message, "header")
        frame_id = _text(_attribute(header, "frame_id"))
        child_frame_id = _text(_attribute(message, "child_frame_id"))
        if frame_id is None:
            reasons.append("frame_id_missing")
        if child_frame_id is None:
            reasons.append("child_frame_id_missing")
        if frame_id is not None and child_frame_id == frame_id:
            reasons.append("frames_not_distinct")

        timing = _timestamp_timing(
            message,
            received_stamp_ns=received_stamp_ns,
            max_source_age_s=self.odom_source_max_age_s,
            future_tolerance_s=self.future_tolerance_s,
        )
        timing_reason = _timing_fault(timing)
        if timing_reason:
            reasons.append(timing_reason)

        pose = _attribute(_attribute(message, "pose"), "pose")
        position = _attribute(pose, "position")
        orientation = _attribute(pose, "orientation")
        position_values = [
            _finite_float(_attribute(position, axis)) for axis in ("x", "y", "z")
        ]
        if any(value is None for value in position_values):
            reasons.append("position_invalid")

        quaternion = [
            _finite_float(_attribute(orientation, axis))
            for axis in ("x", "y", "z", "w")
        ]
        if any(value is None for value in quaternion):
            reasons.append("orientation_invalid")
        else:
            norm = math.sqrt(sum(float(value) ** 2 for value in quaternion))
            if not 0.99 <= norm <= 1.01:
                reasons.append("orientation_not_normalized")

        twist = _attribute(_attribute(message, "twist"), "twist")
        for vector_name in ("linear", "angular"):
            vector = _attribute(twist, vector_name)
            values = [
                _finite_float(_attribute(vector, axis)) for axis in ("x", "y", "z")
            ]
            if any(value is None for value in values):
                reasons.append(f"twist_{vector_name}_invalid")

        for container_name in ("pose", "twist"):
            covariance = _sequence(
                _attribute(_attribute(message, container_name), "covariance")
            )
            if covariance is None or len(covariance) != 36:
                reasons.append(f"{container_name}_covariance_invalid")
                continue
            if any(_finite_float(value) is None for value in covariance):
                reasons.append(f"{container_name}_covariance_invalid")

        odometry_sample = (
            extract_normalized_odometry_sample(message) if not reasons else None
        )
        return SpatialValidation(
            valid=not reasons,
            reasons=_unique(reasons),
            frame_id=frame_id,
            child_frame_id=child_frame_id,
            timing=timing,
            units={
                "position": "meter",
                "orientation": "unit_quaternion",
                "linear_velocity": "meter_per_second",
                "angular_velocity": "radian_per_second",
            },
            odometry_sample=odometry_sample,
        )

    def validate_point_cloud(
        self, message: object, *, received_stamp_ns: int | None = None
    ) -> SpatialValidation:
        reasons: list[str] = []
        header = _attribute(message, "header")
        frame_id = _text(_attribute(header, "frame_id"))
        if frame_id is None:
            reasons.append("frame_id_missing")

        timing = _timestamp_timing(
            message,
            received_stamp_ns=received_stamp_ns,
            max_source_age_s=self.cloud_source_max_age_s,
            future_tolerance_s=self.future_tolerance_s,
        )
        timing_reason = _timing_fault(timing)
        if timing_reason:
            reasons.append(timing_reason)

        height = _integer(_attribute(message, "height"))
        width = _integer(_attribute(message, "width"))
        point_step = _integer(_attribute(message, "point_step"))
        row_step = _integer(_attribute(message, "row_step"))
        if height is None or height < 1 or width is None or width < 1:
            reasons.append("cloud_dimensions_invalid")
        if point_step is None or point_step < 1:
            reasons.append("point_step_invalid")
        if row_step is None or row_step < 1:
            reasons.append("row_step_invalid")
        if (
            width is not None
            and width > 0
            and point_step is not None
            and point_step > 0
            and row_step is not None
            and row_step < width * point_step
        ):
            reasons.append("row_step_too_small")

        fields = _sequence(_attribute(message, "fields"))
        fields_by_name = (
            {
                name: field
                for field in fields
                if (name := _text(_attribute(field, "name"))) is not None
            }
            if fields is not None
            else {}
        )
        if not {"x", "y", "z"}.issubset(fields_by_name):
            reasons.append("xyz_fields_missing")
        elif point_step is not None and point_step > 0:
            for axis in ("x", "y", "z"):
                field = fields_by_name[axis]
                datatype = _integer(_attribute(field, "datatype"))
                count = _integer(_attribute(field, "count"))
                offset = _integer(_attribute(field, "offset"))
                byte_width = {7: 4, 8: 8}.get(datatype)
                if (
                    byte_width is None
                    or count != 1
                    or offset is None
                    or offset < 0
                    or offset + byte_width > point_step
                ):
                    reasons.append(f"{axis}_field_layout_invalid")

        data = _attribute(message, "data")
        try:
            data_length = len(data)  # type: ignore[arg-type]
        except (TypeError, AttributeError):
            data_length = -1
        expected_length = (
            row_step * height
            if row_step is not None
            and row_step > 0
            and height is not None
            and height > 0
            else None
        )
        if expected_length is None or data_length < expected_length:
            reasons.append("cloud_data_incomplete")

        return SpatialValidation(
            valid=not reasons,
            reasons=_unique(reasons),
            frame_id=frame_id,
            child_frame_id=None,
            timing=timing,
            units={
                "coordinates": "meter",
                "projected_scan_angles": "radian",
                "projected_scan_ranges": "meter",
            },
        )

    def odometry_is_valid(self, message: object) -> bool:
        """Compatibility helper; full validation is performed without age checks."""

        return self.validate_odometry(message).valid
