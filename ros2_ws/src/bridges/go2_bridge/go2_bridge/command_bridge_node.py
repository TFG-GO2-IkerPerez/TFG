from __future__ import annotations

import os
from pathlib import Path
import stat
from typing import Callable

from go2_bridge.authority import validate_command_set_approval
from go2_bridge.command_bridge import (
    BridgeRuntimeConfig,
    create_ros_node as create_base_ros_node,
)
from go2_bridge.robot_identity import (
    ObservedRobotIdentityLatch,
    ROBOT_IDENTITY_SNAPSHOT_SCHEMA,
    RobotIdentityNotReadyError,
    RobotIdentityRejectedError,
)
from go2_bridge.sdk2_publisher import SDK2_API_IDS


DEFAULT_LOW_STATE_TOPIC = "/lowstate"
IDENTITY_SALT_PATH_ENV = "TFG_GO2_IDENTITY_SALT_PATH"
IDENTITY_REQUIRED_SAMPLES_ENV = "TFG_GO2_IDENTITY_REQUIRED_SAMPLES"
IDENTITY_MAX_AGE_ENV = "TFG_GO2_IDENTITY_MAX_AGE_S"
MAX_PRIVATE_SALT_BYTES = 1024


class RobotIdentityCommandGate:
    """Sanitized command-facing wrapper around the pure identity latch."""

    def __init__(
        self,
        latch: ObservedRobotIdentityLatch | None,
        *,
        configuration_state: str,
    ) -> None:
        self._latch = latch
        self._configuration_state = configuration_state
        self._source_available = False

    def set_source_available(self, available: bool) -> None:
        self._source_available = bool(available)

    def observe(self, low_state: object) -> dict[str, object]:
        if self._latch is None or not self._source_available:
            raise RobotIdentityNotReadyError("Robot identity source is unavailable.")
        return self._latch.observe(low_state)

    def require_for_command(self, *, is_stop: bool) -> dict[str, str] | None:
        if is_stop:
            return None
        if self._latch is None or not self._source_available:
            raise RuntimeError("Robot identity unavailable; Move rejected.")
        try:
            return self._latch.require_for_command(is_stop=False)
        except (RobotIdentityNotReadyError, RobotIdentityRejectedError) as exc:
            raise RuntimeError("Robot identity not approved; Move rejected.") from exc

    def snapshot(self) -> dict[str, object]:
        if self._latch is None:
            return {
                "schema": ROBOT_IDENTITY_SNAPSHOT_SCHEMA,
                "state": "unavailable",
                "confirmed": False,
                "fresh": False,
                "configured": False,
                "source_available": self._source_available,
                "configuration_state": self._configuration_state,
            }
        snapshot = self._latch.snapshot()
        snapshot.update(
            {
                "configured": True,
                "source_available": self._source_available,
                "configuration_state": self._configuration_state,
            }
        )
        if not self._source_available:
            snapshot.update(
                {
                    "state": "unavailable",
                    "confirmed": False,
                    "fresh": False,
                }
            )
        return snapshot


class IdentityCheckedSafetyProvider:
    """Require both existing live safety and current robot identity for Move."""

    def __init__(
        self,
        safety_provider: Callable[[], dict[str, object]],
        identity_gate: RobotIdentityCommandGate,
    ) -> None:
        self._safety_provider = safety_provider
        self._identity_gate = identity_gate

    def __call__(self) -> dict[str, object]:
        safety = self._safety_provider()
        if not isinstance(safety, dict):
            raise RuntimeError("Live safety provider returned an invalid value.")
        self._identity_gate.require_for_command(is_stop=False)
        return {**safety, "robot_identity": self._identity_gate.snapshot()}


class IdentityCheckedPublisher:
    """Final publish boundary: no non-stop command can bypass robot identity."""

    def __init__(
        self, publisher: object, identity_gate: RobotIdentityCommandGate
    ) -> None:
        self._publisher = publisher
        self._identity_gate = identity_gate

    def publish(self, command: object) -> None:
        self._identity_gate.require_for_command(
            is_stop=getattr(command, "is_stop", None) is True
        )
        self._publisher.publish(command)  # type: ignore[attr-defined]

    def publish_priority_stop(self, command: object) -> None:
        self._identity_gate.require_for_command(is_stop=True)
        priority = getattr(self._publisher, "publish_priority_stop", None)
        if callable(priority):
            priority(command)
        else:
            self._publisher.publish(command)  # type: ignore[attr-defined]

    def status(self) -> dict[str, object]:
        status = getattr(self._publisher, "status", None)
        publisher_status = status() if callable(status) else {}
        if not isinstance(publisher_status, dict):
            publisher_status = {}
        return {
            **publisher_status,
            "robot_identity": self._identity_gate.snapshot(),
        }


def _read_private_salt(path: Path) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise RuntimeError("Private robot identity salt is unavailable.") from exc
    try:
        details = os.fstat(descriptor)
        mode = stat.S_IMODE(details.st_mode)
        if (
            not stat.S_ISREG(details.st_mode)
            or details.st_uid not in {0, os.geteuid()}
            or mode not in {0o400, 0o600}
            or not 16 <= details.st_size <= MAX_PRIVATE_SALT_BYTES
        ):
            raise RuntimeError("Private robot identity salt is unavailable.")
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            salt = handle.read(MAX_PRIVATE_SALT_BYTES + 1).strip()
    finally:
        os.close(descriptor)
    if not 16 <= len(salt) <= MAX_PRIVATE_SALT_BYTES:
        raise RuntimeError("Private robot identity salt is unavailable.")
    return salt


def build_identity_gate(config: BridgeRuntimeConfig) -> RobotIdentityCommandGate:
    approval_path = config.command_set_approval_path
    salt_path_raw = os.getenv(IDENTITY_SALT_PATH_ENV, "").strip()
    if approval_path is None:
        return RobotIdentityCommandGate(
            None, configuration_state="approval_unavailable"
        )
    if not salt_path_raw:
        return RobotIdentityCommandGate(None, configuration_state="salt_unavailable")
    try:
        required_samples = int(os.getenv(IDENTITY_REQUIRED_SAMPLES_ENV, "3"))
        max_age_s = float(os.getenv(IDENTITY_MAX_AGE_ENV, "1.0"))
        approval = validate_command_set_approval(
            approval_path,
            allowlist_path=config.action_allowlist_path,
            expected_command_set="go2_sport_mode_2026_06",
            expected_api_ids={
                "StopMove": SDK2_API_IDS["StopMove"],
                "Move": SDK2_API_IDS["Move"],
            },
            expected_profile=config.expected_profile,
        )
        robot = approval.get("robot")
        if not isinstance(robot, dict):
            raise RuntimeError("Approved robot identity is unavailable.")
        latch = ObservedRobotIdentityLatch(
            robot,
            salt=_read_private_salt(Path(salt_path_raw).expanduser()),
            required_samples=required_samples,
            max_age_s=max_age_s,
        )
    except (OSError, TypeError, ValueError, RuntimeError):
        return RobotIdentityCommandGate(None, configuration_state="invalid")
    return RobotIdentityCommandGate(latch, configuration_state="ready")


def _load_low_state_binding() -> tuple[type | None, object]:
    try:
        from rclpy.qos import qos_profile_sensor_data
        from unitree_go.msg import LowState
    except ImportError:
        return None, 10
    return LowState, qos_profile_sensor_data


def create_ros_node(
    config: BridgeRuntimeConfig | None = None,
    *,
    base_node_factory: Callable[[BridgeRuntimeConfig], object] = create_base_ros_node,
    identity_gate_factory: Callable[
        [BridgeRuntimeConfig], RobotIdentityCommandGate
    ] = build_identity_gate,
    low_state_binding_loader: Callable[[], tuple[type | None, object]] = (
        _load_low_state_binding
    ),
) -> object:
    resolved = config or BridgeRuntimeConfig.from_env()
    identity_gate = identity_gate_factory(resolved)
    low_state_type, sensor_qos = low_state_binding_loader()
    identity_gate.set_source_available(low_state_type is not None)

    node = base_node_factory(resolved)
    core = getattr(node, "_core", None)
    safety_provider = getattr(core, "_live_safety_provider", None)
    executor = getattr(core, "executor", None)
    publisher = getattr(executor, "publisher", None)
    if core is None or not callable(safety_provider) or publisher is None:
        node.destroy_node()
        raise RuntimeError("Command bridge identity integration is unavailable.")
    core._live_safety_provider = IdentityCheckedSafetyProvider(  # noqa: SLF001
        safety_provider,
        identity_gate,
    )
    executor.publisher = IdentityCheckedPublisher(publisher, identity_gate)
    node._robot_identity_gate = identity_gate  # noqa: SLF001

    warning_emitted = False

    def on_low_state(message: object) -> None:
        nonlocal warning_emitted
        try:
            identity_gate.observe(message)
        except (RobotIdentityNotReadyError, RobotIdentityRejectedError):
            if not warning_emitted:
                node.get_logger().warning(
                    "LowState robot identity rejected; Move remains blocked"
                )
                warning_emitted = True

    if low_state_type is not None:
        node._robot_identity_subscription = node.create_subscription(  # noqa: SLF001
            low_state_type,
            os.getenv("TFG_GO2_LOW_STATE_TOPIC", DEFAULT_LOW_STATE_TOPIC).strip()
            or DEFAULT_LOW_STATE_TOPIC,
            on_low_state,
            sensor_qos,
        )
    else:
        node.get_logger().warning(
            "unitree_go/msg/LowState unavailable; Move remains identity-blocked"
        )

    publish_status = getattr(node, "_publish_status", None)
    if callable(publish_status):
        publish_status(
            {
                "schema": "tfg.go2.command_bridge.status.v1",
                "state": "robot_identity",
                "read_only": True,
                "control_capable": False,
                "robot_identity": identity_gate.snapshot(),
            }
        )
    return node


def main(args: list[str] | None = None) -> None:
    try:
        import rclpy
        from rclpy.executors import ExternalShutdownException
    except ImportError as exc:
        raise RuntimeError("rclpy is required to run the ROS2 node.") from exc

    rclpy.init(args=args)
    node = None
    try:
        node = create_ros_node()
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
