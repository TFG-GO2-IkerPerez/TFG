"""ROS 2 wrapper for the read-only authenticated Go2 action-state adapter."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from typing import Any

from .action_state_adapter import (
    ACTION_STATE_TOPIC,
    BRIDGE_STATUS_TOPIC,
    GO2_BRIDGE_TOPIC,
    AuthenticatedGo2ActionStateAdapter,
    build_authenticated_adapter_from_env,
)


@dataclass(frozen=True)
class _RosBindings:
    rclpy: Any
    node_type: type
    input_qos: Any
    output_qos: Any
    string_type: type


def _load_ros_bindings() -> _RosBindings:
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
    from std_msgs.msg import String

    input_qos = QoSProfile(
        depth=20,
        reliability=ReliabilityPolicy.RELIABLE,
        durability=DurabilityPolicy.VOLATILE,
    )
    output_qos = QoSProfile(
        depth=1,
        reliability=ReliabilityPolicy.RELIABLE,
        durability=DurabilityPolicy.TRANSIENT_LOCAL,
    )
    return _RosBindings(
        rclpy=rclpy,
        node_type=Node,
        input_qos=input_qos,
        output_qos=output_qos,
        string_type=String,
    )


def _topic_parameter(node: object, name: str) -> str:
    value = str(node.get_parameter(name).value).strip()  # type: ignore[attr-defined]
    if not value or not value.startswith("/"):
        raise ValueError(f"{name} must be a non-empty absolute ROS topic")
    return value


def _positive_float_parameter(node: object, name: str) -> float:
    value = float(node.get_parameter(name).value)  # type: ignore[attr-defined]
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError(f"{name} must be finite and positive")
    return value


def _non_negative_float_parameter(node: object, name: str) -> float:
    value = float(node.get_parameter(name).value)  # type: ignore[attr-defined]
    if not math.isfinite(value) or value < 0.0:
        raise ValueError(f"{name} must be finite and non-negative")
    return value


def _positive_int_parameter(node: object, name: str) -> int:
    value = node.get_parameter(name).value  # type: ignore[attr-defined]
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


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


def build_node_type(
    bindings: _RosBindings | None = None,
    *,
    adapter: AuthenticatedGo2ActionStateAdapter | None = None,
) -> type:
    resolved = bindings or _load_ros_bindings()

    class Go2ActionStateAdapterNode(resolved.node_type):
        def __init__(self) -> None:
            super().__init__("go2_action_state_adapter")
            self.declare_parameter("command_topic", GO2_BRIDGE_TOPIC)
            self.declare_parameter("bridge_status_topic", BRIDGE_STATUS_TOPIC)
            self.declare_parameter("action_state_topic", ACTION_STATE_TOPIC)
            self.declare_parameter("target_mode", "HARDWARE_SAFE_LAB")
            self.declare_parameter("terminal_max_age_s", 30.0)
            self.declare_parameter("terminal_future_skew_s", 5.0)
            self.declare_parameter("max_correlations", 256)

            self._topics = {
                name: _topic_parameter(self, name)
                for name in (
                    "command_topic",
                    "bridge_status_topic",
                    "action_state_topic",
                )
            }
            if len(set(self._topics.values())) != len(self._topics):
                raise ValueError("action-state adapter topics must be distinct")
            self.target_mode = (
                str(self.get_parameter("target_mode").value).strip().upper()
            )
            if not self.target_mode.startswith("HARDWARE"):
                raise ValueError(
                    "Go2 action-state adapter requires a hardware target mode"
                )

            self.read_only = True
            self.control_capable = False
            self._adapter = adapter or build_authenticated_adapter_from_env(
                terminal_max_age_s=_positive_float_parameter(
                    self, "terminal_max_age_s"
                ),
                terminal_future_skew_s=_non_negative_float_parameter(
                    self, "terminal_future_skew_s"
                ),
                max_correlations=_positive_int_parameter(self, "max_correlations"),
            )
            self._action_state_publisher = self.create_publisher(
                resolved.string_type,
                self._topics["action_state_topic"],
                resolved.output_qos,
            )
            self._subscriptions = (
                self.create_subscription(
                    resolved.string_type,
                    self._topics["command_topic"],
                    self._handle_command,
                    resolved.input_qos,
                ),
                self.create_subscription(
                    resolved.string_type,
                    self._topics["bridge_status_topic"],
                    self._handle_bridge_status,
                    resolved.input_qos,
                ),
            )
            self.get_logger().info(
                "Read-only Go2 action-state adapter ready; no control interface created"
            )

        def _handle_command(self, message: object) -> None:
            state = self._adapter.action_state_from_raw_command(
                str(getattr(message, "data", ""))
            )
            if state is not None:
                self._action_state_publisher.publish(
                    _json_message(resolved.string_type, state)
                )

        def _handle_bridge_status(self, message: object) -> None:
            state = self._adapter.action_state_from_raw_status(
                str(getattr(message, "data", ""))
            )
            if state is not None:
                self._action_state_publisher.publish(
                    _json_message(resolved.string_type, state)
                )

        def adapter_status(self) -> dict[str, object]:
            return {
                **self._adapter.status(),
                "target_mode": self.target_mode,
                "topics": dict(self._topics),
            }

    return Go2ActionStateAdapterNode


def main(args: list[str] | None = None) -> None:
    try:
        bindings = _load_ros_bindings()
    except ImportError as exc:
        raise RuntimeError(
            "go2_action_state_adapter requires ROS 2 rclpy and std_msgs"
        ) from exc

    bindings.rclpy.init(args=args)
    node = build_node_type(bindings)()
    try:
        bindings.rclpy.spin(node)
    finally:
        node.destroy_node()
        bindings.rclpy.shutdown()


if __name__ == "__main__":  # pragma: no cover
    main()
