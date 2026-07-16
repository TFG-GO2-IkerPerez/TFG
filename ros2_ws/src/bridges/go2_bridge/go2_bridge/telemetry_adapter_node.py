"""ROS 2 node exposing validated, read-only Unitree telemetry observations."""

from __future__ import annotations

import importlib
import json
import math
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from .authority import TelemetryAuthoritySigner, load_authority_key_from_env
from .telemetry_adapter import (
    NANOSECONDS_PER_SECOND,
    OdometrySample,
    UnitreeTelemetryAdapter,
)


@dataclass(frozen=True)
class _RosBindings:
    rclpy: Any
    node_type: type
    sensor_qos: Any
    state_qos: Any
    string_type: type
    odometry_type: type
    point_cloud_type: type
    low_state_type: type | None
    sport_mode_state_type: type | None


@dataclass
class _SourceState:
    topic: str
    message_type: str
    supported: bool
    source_kind: str
    max_receive_age_s: float
    max_source_age_s: float
    valid: bool = False
    seen: bool = False
    validation_reasons: tuple[str, ...] = ()
    received_stamp_ns: int | None = None
    last_receive_monotonic_ns: int | None = None
    source_stamp_ns: int | None = None
    source_marker: int | None = None
    source_changed_monotonic_ns: int | None = None
    source_status: str = "unseen"
    frame_id: str | None = None
    child_frame_id: str | None = None
    units: dict[str, str] | None = None

    def observe(
        self,
        *,
        valid: bool,
        reasons: tuple[str, ...],
        received_stamp_ns: int,
        received_monotonic_ns: int,
        source_stamp_ns: int | None,
        source_marker: int | None,
        source_status: str,
        frame_id: str | None,
        child_frame_id: str | None,
        units: dict[str, str],
    ) -> None:
        if source_marker is not None and source_marker != self.source_marker:
            self.source_changed_monotonic_ns = received_monotonic_ns
        self.valid = bool(valid)
        self.seen = True
        self.validation_reasons = tuple(reasons)
        self.received_stamp_ns = received_stamp_ns
        self.last_receive_monotonic_ns = received_monotonic_ns
        self.source_stamp_ns = source_stamp_ns
        self.source_marker = source_marker
        self.source_status = source_status
        self.frame_id = frame_id
        self.child_frame_id = child_frame_id
        self.units = dict(units)

    def snapshot(self, *, now_ros_ns: int, now_monotonic_ns: int) -> dict[str, object]:
        receive_age_s = (
            None
            if self.last_receive_monotonic_ns is None
            else max(
                0.0,
                (now_monotonic_ns - self.last_receive_monotonic_ns)
                / NANOSECONDS_PER_SECOND,
            )
        )
        receive_freshness = (
            "unsupported"
            if not self.supported
            else (
                "unseen"
                if receive_age_s is None
                else "fresh" if receive_age_s <= self.max_receive_age_s else "stale"
            )
        )

        source_age_s: float | None = None
        if not self.supported:
            source_freshness = "unsupported"
        elif not self.seen:
            source_freshness = "unseen"
        elif self.source_kind in {"vendor_tick", "message_sequence_stamp"}:
            source_age_s = (
                None
                if self.source_changed_monotonic_ns is None
                else max(
                    0.0,
                    (now_monotonic_ns - self.source_changed_monotonic_ns)
                    / NANOSECONDS_PER_SECOND,
                )
            )
            source_freshness = (
                self.source_status
                if source_age_s is None
                else "fresh" if source_age_s <= self.max_source_age_s else "stale"
            )
        elif self.source_stamp_ns is None:
            source_freshness = self.source_status
        else:
            source_age_s = (now_ros_ns - self.source_stamp_ns) / NANOSECONDS_PER_SECOND
            if source_age_s < -0.1:
                source_freshness = "future"
            elif source_age_s > self.max_source_age_s:
                source_freshness = "stale"
            else:
                source_freshness = "fresh"

        ready = bool(
            self.supported
            and self.seen
            and self.valid
            and receive_freshness == "fresh"
            and source_freshness == "fresh"
        )
        return {
            "topic": self.topic,
            "message_type": self.message_type,
            "supported": self.supported,
            "seen": self.seen,
            "valid": self.valid,
            "ready": ready,
            "validation_reasons": list(self.validation_reasons),
            "frame_id": self.frame_id,
            "child_frame_id": self.child_frame_id,
            "units": dict(self.units or {}),
            "receive": {
                "stamp_ns": self.received_stamp_ns,
                "clock": "ros_clock",
                "age_s": receive_age_s,
                "max_age_s": self.max_receive_age_s,
                "freshness": receive_freshness,
            },
            "source": {
                "kind": self.source_kind,
                "stamp_ns": self.source_stamp_ns,
                "marker": self.source_marker,
                "age_s": source_age_s,
                "max_age_s": self.max_source_age_s,
                "freshness": source_freshness,
            },
        }


def _load_ros_bindings() -> _RosBindings:
    import rclpy
    from nav_msgs.msg import Odometry
    from rclpy.node import Node
    from rclpy.qos import (
        DurabilityPolicy,
        QoSProfile,
        ReliabilityPolicy,
        qos_profile_sensor_data,
    )
    from sensor_msgs.msg import PointCloud2
    from std_msgs.msg import String

    low_state_type: type | None = None
    sport_mode_state_type: type | None = None
    try:
        unitree_messages = importlib.import_module("unitree_go.msg")
    except ImportError:
        unitree_messages = None
    if unitree_messages is not None:
        low_state_type = getattr(unitree_messages, "LowState", None)
        sport_mode_state_type = getattr(unitree_messages, "SportModeState", None)

    state_qos = QoSProfile(
        depth=10,
        reliability=ReliabilityPolicy.RELIABLE,
        durability=DurabilityPolicy.VOLATILE,
    )
    return _RosBindings(
        rclpy=rclpy,
        node_type=Node,
        sensor_qos=qos_profile_sensor_data,
        state_qos=state_qos,
        string_type=String,
        odometry_type=Odometry,
        point_cloud_type=PointCloud2,
        low_state_type=low_state_type,
        sport_mode_state_type=sport_mode_state_type,
    )


def _json_message(string_type: type, payload: dict[str, object]) -> object:
    return string_type(
        data=json.dumps(
            payload,
            allow_nan=False,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        )
    )


def _positive_parameter(node: object, name: str) -> float:
    value = float(node.get_parameter(name).value)  # type: ignore[attr-defined]
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError(f"{name} must be finite and positive")
    return value


def _topic_parameter(node: object, name: str) -> str:
    value = str(node.get_parameter(name).value).strip()  # type: ignore[attr-defined]
    if not value:
        raise ValueError(f"{name} must not be empty")
    return value


def build_node_type(
    bindings: _RosBindings | None = None,
    *,
    monotonic_ns: Callable[[], int] = time.monotonic_ns,
    telemetry_signer: object | None = None,
) -> type:
    resolved = bindings or _load_ros_bindings()

    class UnitreeTelemetryAdapterNode(resolved.node_type):
        def __init__(self) -> None:
            super().__init__("go2_telemetry_adapter")
            self.declare_parameter("low_state_topic", "/lowstate")
            self.declare_parameter("sport_mode_state_topic", "/sportmodestate")
            self.declare_parameter("odom_source_topic", "/utlidar/robot_odom")
            self.declare_parameter("cloud_source_topic", "/utlidar/cloud")
            self.declare_parameter("health_topic", "/tfg/go2/health")
            self.declare_parameter("motion_mode_topic", "/tfg/go2/motion_mode")
            self.declare_parameter("odom_topic", "/tfg/go2/odom")
            self.declare_parameter("cloud_topic", "/tfg/go2/cloud")
            self.declare_parameter(
                "telemetry_status_topic", "/tfg/go2/telemetry_status"
            )
            self.declare_parameter("odom_max_age_s", 0.5)
            self.declare_parameter("cloud_max_age_s", 1.0)
            self.declare_parameter("low_state_max_age_s", 1.0)
            self.declare_parameter("sport_mode_max_age_s", 2.0)
            self.declare_parameter("status_period_s", 0.5)

            topics = {
                name: _topic_parameter(self, name)
                for name in (
                    "low_state_topic",
                    "sport_mode_state_topic",
                    "odom_source_topic",
                    "cloud_source_topic",
                    "health_topic",
                    "motion_mode_topic",
                    "odom_topic",
                    "cloud_topic",
                    "telemetry_status_topic",
                )
            }
            source_topics = {
                topics["low_state_topic"],
                topics["sport_mode_state_topic"],
                topics["odom_source_topic"],
                topics["cloud_source_topic"],
            }
            output_topics = {
                topics["health_topic"],
                topics["motion_mode_topic"],
                topics["odom_topic"],
                topics["cloud_topic"],
                topics["telemetry_status_topic"],
            }
            if len(output_topics) != 5:
                raise ValueError("adapter output topics must be distinct")
            if source_topics & output_topics:
                raise ValueError("source and output topics must be distinct")

            max_ages = {
                "odom": _positive_parameter(self, "odom_max_age_s"),
                "cloud": _positive_parameter(self, "cloud_max_age_s"),
                "low_state": _positive_parameter(self, "low_state_max_age_s"),
                "sport_mode": _positive_parameter(self, "sport_mode_max_age_s"),
            }
            status_period_s = _positive_parameter(self, "status_period_s")
            self._adapter = UnitreeTelemetryAdapter(
                odom_source_max_age_s=max_ages["odom"],
                cloud_source_max_age_s=max_ages["cloud"],
                sport_source_max_age_s=max_ages["sport_mode"],
            )
            self._monotonic_ns = monotonic_ns
            self._state_lock = threading.RLock()
            self._safety_snapshot: dict[str, dict[str, object]] = {
                "health": {
                    "battery_soc": None,
                    "motor_temp_c": None,
                    "fault": True,
                },
                "motion_mode": {"mode": None, "fault": True},
            }
            self._odometry_sample: OdometrySample | None = None
            self._telemetry_signer = telemetry_signer
            self._telemetry_authority_error: str | None = None
            self._telemetry_sequence = max(1, time.time_ns())
            if self._telemetry_signer is None:
                try:
                    authority_key = load_authority_key_from_env(required=True)
                    assert authority_key is not None
                    self._telemetry_signer = TelemetryAuthoritySigner(authority_key)
                except (AssertionError, ValueError) as exc:
                    self._telemetry_authority_error = str(exc)
            self._topics = topics
            self._sources = {
                "low_state": _SourceState(
                    topic=topics["low_state_topic"],
                    message_type="unitree_go/msg/LowState",
                    supported=resolved.low_state_type is not None,
                    source_kind="vendor_tick",
                    max_receive_age_s=max_ages["low_state"],
                    max_source_age_s=max_ages["low_state"],
                ),
                "sport_mode": _SourceState(
                    topic=topics["sport_mode_state_topic"],
                    message_type="unitree_go/msg/SportModeState",
                    supported=resolved.sport_mode_state_type is not None,
                    source_kind="message_sequence_stamp",
                    max_receive_age_s=max_ages["sport_mode"],
                    max_source_age_s=max_ages["sport_mode"],
                ),
                "odometry": _SourceState(
                    topic=topics["odom_source_topic"],
                    message_type="nav_msgs/msg/Odometry",
                    supported=True,
                    source_kind="message_stamp",
                    max_receive_age_s=max_ages["odom"],
                    max_source_age_s=max_ages["odom"],
                ),
                "point_cloud": _SourceState(
                    topic=topics["cloud_source_topic"],
                    message_type="sensor_msgs/msg/PointCloud2",
                    supported=True,
                    source_kind="message_stamp",
                    max_receive_age_s=max_ages["cloud"],
                    max_source_age_s=max_ages["cloud"],
                ),
            }

            self._health_publisher = self.create_publisher(
                resolved.string_type, topics["health_topic"], resolved.state_qos
            )
            self._motion_mode_publisher = self.create_publisher(
                resolved.string_type, topics["motion_mode_topic"], resolved.state_qos
            )
            self._odom_publisher = self.create_publisher(
                resolved.odometry_type, topics["odom_topic"], resolved.sensor_qos
            )
            self._cloud_publisher = self.create_publisher(
                resolved.point_cloud_type, topics["cloud_topic"], resolved.sensor_qos
            )
            self._status_publisher = self.create_publisher(
                resolved.string_type,
                topics["telemetry_status_topic"],
                resolved.state_qos,
            )

            # Keep application references separate from rclpy.Node's private
            # _subscriptions collection. Reusing that name duplicates optional
            # subscriptions and makes Node.destroy_node() fail during shutdown.
            self._source_subscriptions: list[object] = [
                self.create_subscription(
                    resolved.odometry_type,
                    topics["odom_source_topic"],
                    self._handle_odometry,
                    resolved.sensor_qos,
                ),
                self.create_subscription(
                    resolved.point_cloud_type,
                    topics["cloud_source_topic"],
                    self._handle_point_cloud,
                    resolved.sensor_qos,
                ),
            ]
            if resolved.low_state_type is not None:
                self._source_subscriptions.append(
                    self.create_subscription(
                        resolved.low_state_type,
                        topics["low_state_topic"],
                        self._handle_low_state,
                        resolved.sensor_qos,
                    )
                )
            else:
                self.get_logger().warning(
                    "unitree_go/msg/LowState unavailable; health remains fail-closed"
                )
            if resolved.sport_mode_state_type is not None:
                self._source_subscriptions.append(
                    self.create_subscription(
                        resolved.sport_mode_state_type,
                        topics["sport_mode_state_topic"],
                        self._handle_sport_mode_state,
                        resolved.sensor_qos,
                    )
                )
            else:
                self.get_logger().warning(
                    "unitree_go/msg/SportModeState unavailable; motion mode remains fail-closed"
                )

            self._status_timer = self.create_timer(
                status_period_s, self._publish_telemetry_status
            )
            self._publish_telemetry_status()
            self.get_logger().info(
                "Read-only Unitree telemetry adapter ready; no control interfaces created"
            )

        def _now_ros_ns(self) -> int:
            now = self.get_clock().now()
            nanoseconds = getattr(now, "nanoseconds", None)
            if isinstance(nanoseconds, int):
                return nanoseconds
            stamp = now.to_msg()
            return int(stamp.sec) * NANOSECONDS_PER_SECOND + int(stamp.nanosec)

        def _observe(
            self,
            source_name: str,
            *,
            valid: bool,
            reasons: tuple[str, ...],
            received_stamp_ns: int,
            source_stamp_ns: int | None,
            source_marker: int | None,
            source_status: str,
            frame_id: str | None,
            child_frame_id: str | None,
            units: dict[str, str],
            received_monotonic_ns: int | None = None,
        ) -> None:
            self._sources[source_name].observe(
                valid=valid,
                reasons=reasons,
                received_stamp_ns=received_stamp_ns,
                received_monotonic_ns=(
                    self._monotonic_ns()
                    if received_monotonic_ns is None
                    else received_monotonic_ns
                ),
                source_stamp_ns=source_stamp_ns,
                source_marker=source_marker,
                source_status=source_status,
                frame_id=frame_id,
                child_frame_id=child_frame_id,
                units=units,
            )

        def _route_payload(
            self, payload: dict[str, object], *, source: str, output: str
        ) -> dict[str, object]:
            return {
                **payload,
                "source_topic": self._topics[source],
                "canonical_topic": self._topics[output],
                "read_only": True,
                "control_capable": False,
            }

        def _handle_low_state(self, message: object) -> None:
            received_stamp_ns = self._now_ros_ns()
            received_monotonic_ns = self._monotonic_ns()
            telemetry = self._adapter.adapt_low_state(
                message, received_stamp_ns=received_stamp_ns
            )
            reasons = list(telemetry.fault_reasons)
            source_state = self._sources["low_state"]
            if (
                telemetry.source_tick is not None
                and telemetry.source_tick == source_state.source_marker
                and source_state.source_changed_monotonic_ns is not None
                and (received_monotonic_ns - source_state.source_changed_monotonic_ns)
                / NANOSECONDS_PER_SECOND
                > source_state.max_source_age_s
            ):
                reasons.append("source_tick_stale")
            fault_reasons = tuple(dict.fromkeys(reasons))
            fault = bool(fault_reasons)
            payload = self._route_payload(
                telemetry.to_payload(), source="low_state_topic", output="health_topic"
            )
            payload["fault"] = fault
            payload["fault_reasons"] = list(fault_reasons)
            with self._state_lock:
                self._observe(
                    "low_state",
                    valid=not fault,
                    reasons=fault_reasons,
                    received_stamp_ns=received_stamp_ns,
                    source_stamp_ns=None,
                    source_marker=telemetry.source_tick,
                    source_status=(
                        "present" if telemetry.source_tick is not None else "invalid"
                    ),
                    frame_id=None,
                    child_frame_id=None,
                    units={
                        "battery_soc": "ratio_0_to_1",
                        "motor_temperature": "degree_celsius",
                        "source_tick": "vendor_tick_unknown_period",
                    },
                    received_monotonic_ns=received_monotonic_ns,
                )
                self._safety_snapshot["health"] = {
                    "battery_soc": payload["battery_soc"],
                    "motor_temp_c": payload["motor_temp_c"],
                    "fault": payload["fault"],
                }
            self._health_publisher.publish(_json_message(resolved.string_type, payload))

        def _handle_sport_mode_state(self, message: object) -> None:
            received_stamp_ns = self._now_ros_ns()
            received_monotonic_ns = self._monotonic_ns()
            telemetry = self._adapter.adapt_sport_mode_state(
                message, received_stamp_ns=received_stamp_ns
            )
            reasons = list(telemetry.fault_reasons)
            source_state = self._sources["sport_mode"]
            if (
                telemetry.timing.source_stamp_ns is not None
                and telemetry.timing.source_stamp_ns == source_state.source_marker
                and source_state.source_changed_monotonic_ns is not None
                and (received_monotonic_ns - source_state.source_changed_monotonic_ns)
                / NANOSECONDS_PER_SECOND
                > source_state.max_source_age_s
            ):
                reasons.append("source_stamp_not_advancing")
            fault_reasons = tuple(dict.fromkeys(reasons))
            fault = bool(fault_reasons)
            payload = self._route_payload(
                telemetry.to_payload(),
                source="sport_mode_state_topic",
                output="motion_mode_topic",
            )
            payload["mode"] = None if fault else telemetry.mode
            payload["fault"] = fault
            payload["fault_reasons"] = list(fault_reasons)
            with self._state_lock:
                self._observe(
                    "sport_mode",
                    valid=not fault,
                    reasons=fault_reasons,
                    received_stamp_ns=received_stamp_ns,
                    source_stamp_ns=telemetry.timing.source_stamp_ns,
                    source_marker=telemetry.timing.source_stamp_ns,
                    source_status=telemetry.timing.source_freshness,
                    frame_id=None,
                    child_frame_id=None,
                    units={
                        "sport_mode": "unitree_sport_mode_enum",
                        "gait_type": "unitree_gait_type_enum",
                        "error_code": "unitree_error_code",
                    },
                    received_monotonic_ns=received_monotonic_ns,
                )
                self._safety_snapshot["motion_mode"] = {
                    "mode": payload["mode"],
                    "fault": payload["fault"],
                }
            self._motion_mode_publisher.publish(
                _json_message(resolved.string_type, payload)
            )

        def _handle_odometry(self, message: object) -> None:
            received_stamp_ns = self._now_ros_ns()
            validation = self._adapter.validate_odometry(
                message, received_stamp_ns=received_stamp_ns
            )
            with self._state_lock:
                self._observe(
                    "odometry",
                    valid=validation.valid,
                    reasons=validation.reasons,
                    received_stamp_ns=received_stamp_ns,
                    source_stamp_ns=validation.timing.source_stamp_ns,
                    source_marker=validation.timing.source_stamp_ns,
                    source_status=validation.timing.source_freshness,
                    frame_id=validation.frame_id,
                    child_frame_id=validation.child_frame_id,
                    units=validation.units,
                )
                self._odometry_sample = (
                    validation.odometry_sample if validation.valid else None
                )
            if validation.valid:
                self._odom_publisher.publish(message)

        def _handle_point_cloud(self, message: object) -> None:
            received_stamp_ns = self._now_ros_ns()
            validation = self._adapter.validate_point_cloud(
                message, received_stamp_ns=received_stamp_ns
            )
            with self._state_lock:
                self._observe(
                    "point_cloud",
                    valid=validation.valid,
                    reasons=validation.reasons,
                    received_stamp_ns=received_stamp_ns,
                    source_stamp_ns=validation.timing.source_stamp_ns,
                    source_marker=validation.timing.source_stamp_ns,
                    source_status=validation.timing.source_freshness,
                    frame_id=validation.frame_id,
                    child_frame_id=None,
                    units=validation.units,
                )
            if validation.valid:
                self._cloud_publisher.publish(message)

        def _publish_telemetry_status(self) -> None:
            now_ros_ns = self._now_ros_ns()
            now_monotonic_ns = self._monotonic_ns()
            with self._state_lock:
                sources = {
                    name: state.snapshot(
                        now_ros_ns=now_ros_ns,
                        now_monotonic_ns=now_monotonic_ns,
                    )
                    for name, state in self._sources.items()
                }
                safety_snapshot = {
                    name: dict(values) for name, values in self._safety_snapshot.items()
                }
                odometry_sample = (
                    None
                    if self._odometry_sample is None
                    else self._odometry_sample.to_payload()
                )
            source_manifest = {
                name: {
                    "topic": source["topic"],
                    "message_type": source["message_type"],
                    "ready": source["ready"],
                    "receive_freshness": source["receive"]["freshness"],
                    "source_freshness": source["source"]["freshness"],
                }
                for name, source in sources.items()
            }
            payload = {
                "schema": "tfg.go2.telemetry-status.v1",
                "generated_at_ns": now_ros_ns,
                "clock": "ros_clock",
                "read_only": True,
                "control_capable": False,
                "decision_authority": "observation_and_motion_safety_only",
                "motion_safety_inputs_ready": all(
                    bool(source["ready"]) for source in sources.values()
                ),
                "safety_snapshot": safety_snapshot,
                "source_manifest": source_manifest,
                "sources": sources,
                "outputs": {
                    "health": self._topics["health_topic"],
                    "motion_mode": self._topics["motion_mode_topic"],
                    "odometry": self._topics["odom_topic"],
                    "point_cloud": self._topics["cloud_topic"],
                    "telemetry_status": self._topics["telemetry_status_topic"],
                },
            }
            if odometry_sample is not None:
                payload["odometry_sample"] = odometry_sample
            signer = self._telemetry_signer
            if signer is None:
                payload["authority_ready"] = False
                payload["authority_error"] = (
                    self._telemetry_authority_error
                    or "telemetry authority signer is not configured"
                )
            else:
                self._telemetry_sequence += 1
                payload["authority_ready"] = True
                sign = getattr(signer, "sign", None)
                try:
                    if not callable(sign):
                        raise TypeError("telemetry authority signer is invalid")
                    signed = sign(payload, sequence=self._telemetry_sequence)
                    if not isinstance(signed, dict):
                        raise TypeError(
                            "telemetry authority signer returned invalid data"
                        )
                    payload = signed
                    self._telemetry_authority_error = None
                except Exception as exc:
                    self._telemetry_authority_error = str(exc)
                    payload["authority_ready"] = False
                    payload["authority_error"] = str(exc)
            self._status_publisher.publish(_json_message(resolved.string_type, payload))

    return UnitreeTelemetryAdapterNode


def main(args: list[str] | None = None) -> None:
    try:
        bindings = _load_ros_bindings()
    except ImportError as exc:
        raise RuntimeError(
            "go2_telemetry_adapter requires ROS 2 nav_msgs/sensor_msgs/std_msgs"
        ) from exc

    from rclpy.executors import ExternalShutdownException

    bindings.rclpy.init(args=args)
    node = None
    try:
        node = build_node_type(bindings)()
        bindings.rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        if node is not None:
            node.destroy_node()
        if bindings.rclpy.ok():
            bindings.rclpy.shutdown()


if __name__ == "__main__":  # pragma: no cover
    main()
