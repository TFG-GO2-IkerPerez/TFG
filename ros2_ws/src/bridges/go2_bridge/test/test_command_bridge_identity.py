from __future__ import annotations

from types import SimpleNamespace

import pytest

from go2_bridge.command_bridge import BridgeRuntimeConfig
from go2_bridge.command_bridge_node import (
    IdentityCheckedPublisher,
    IdentityCheckedSafetyProvider,
    RobotIdentityCommandGate,
    create_ros_node,
)
from go2_bridge.robot_identity import (
    ObservedRobotIdentityLatch,
    canonicalize_lowstate_identity,
)


SALT = b"private-command-bridge-test-salt"
SN = (1_111_111_111, 2_222_222_222)
VERSION = (12, 34)


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def _low_state(*, tick: int, sn: tuple[int, int] = SN) -> SimpleNamespace:
    return SimpleNamespace(sn=list(sn), version=list(VERSION), tick=tick)


def _gate(clock: FakeClock) -> RobotIdentityCommandGate:
    approved = canonicalize_lowstate_identity(
        _low_state(tick=1), salt=SALT
    ).approval_robot(include_scheme=False)
    latch = ObservedRobotIdentityLatch(
        approved,
        salt=SALT,
        required_samples=2,
        max_age_s=0.5,
        clock=clock,
    )
    return RobotIdentityCommandGate(latch, configuration_state="ready")


def test_stop_bypasses_unavailable_identity_but_move_fails_closed() -> None:
    gate = RobotIdentityCommandGate(None, configuration_state="salt_unavailable")
    published: list[object] = []
    publisher = IdentityCheckedPublisher(
        SimpleNamespace(publish=published.append), gate
    )
    stop = SimpleNamespace(is_stop=True)

    assert gate.require_for_command(is_stop=True) is None
    publisher.publish_priority_stop(stop)
    assert published == [stop]
    with pytest.raises(RuntimeError, match="identity unavailable"):
        gate.require_for_command(is_stop=False)
    with pytest.raises(RuntimeError, match="identity unavailable"):
        publisher.publish(SimpleNamespace(is_stop=False))
    assert published == [stop]


def test_composed_provider_requires_each_fresh_exact_identity_check() -> None:
    clock = FakeClock()
    gate = _gate(clock)
    gate.set_source_available(True)
    provider = IdentityCheckedSafetyProvider(lambda: {"movement_allowed": True}, gate)

    with pytest.raises(RuntimeError, match="not approved"):
        provider()
    gate.observe(_low_state(tick=10))
    gate.observe(_low_state(tick=11))
    assert provider()["robot_identity"]["confirmed"] is True
    assert provider()["robot_identity"]["confirmed"] is True

    clock.now += 0.501
    with pytest.raises(RuntimeError, match="not approved"):
        provider()


def test_ros_wrapper_adds_read_only_lowstate_and_sanitizes_rejection() -> None:
    clock = FakeClock()
    gate = _gate(clock)

    class FakeCore:
        def __init__(self) -> None:
            self._live_safety_provider = lambda: {"movement_allowed": True}
            self.executor = SimpleNamespace(
                publisher=SimpleNamespace(publish=lambda _command: None)
            )

    class FakeLogger:
        def __init__(self) -> None:
            self.warnings: list[str] = []

        def warning(self, message: str) -> None:
            self.warnings.append(message)

    class FakeNode:
        def __init__(self) -> None:
            self._core = FakeCore()
            self.logger = FakeLogger()
            self.subscriptions: list[tuple[object, str, object, object]] = []
            self.statuses: list[dict[str, object]] = []

        def create_subscription(
            self,
            message_type: object,
            topic: str,
            callback: object,
            qos: object,
        ) -> object:
            subscription = (message_type, topic, callback, qos)
            self.subscriptions.append(subscription)
            return subscription

        def get_logger(self) -> FakeLogger:
            return self.logger

        def _publish_status(self, payload: dict[str, object]) -> None:
            self.statuses.append(payload)

        @staticmethod
        def destroy_node() -> bool:
            return True

    class FakeLowState:
        pass

    node = create_ros_node(
        BridgeRuntimeConfig(backend="sdk2"),
        base_node_factory=lambda _config: FakeNode(),
        identity_gate_factory=lambda _config: gate,
        low_state_binding_loader=lambda: (FakeLowState, "sensor_qos"),
    )

    assert [(item[0], item[1], item[3]) for item in node.subscriptions] == [
        (FakeLowState, "/lowstate", "sensor_qos")
    ]
    assert node.statuses[-1]["read_only"] is True
    assert node.statuses[-1]["control_capable"] is False
    provider = node._core._live_safety_provider
    with pytest.raises(RuntimeError, match="not approved"):
        provider()

    callback = node.subscriptions[0][2]
    callback(_low_state(tick=1))
    callback(_low_state(tick=2))
    assert provider()["robot_identity"]["confirmed"] is True

    callback(_low_state(tick=3, sn=(SN[0], SN[1] - 1)))
    rendered = "\n".join(node.logger.warnings)
    assert "rejected" in rendered
    assert str(SN[0]) not in rendered
    assert str(SN[1] - 1) not in rendered
    assert SALT.decode("ascii") not in rendered
    assert "sha256:" not in rendered


def test_missing_lowstate_type_keeps_move_blocked_without_control_subscription() -> (
    None
):
    clock = FakeClock()
    gate = _gate(clock)

    class FakeCore:
        def __init__(self) -> None:
            self._live_safety_provider = lambda: {"movement_allowed": True}
            self.executor = SimpleNamespace(
                publisher=SimpleNamespace(publish=lambda _command: None)
            )

    class FakeNode:
        def __init__(self) -> None:
            self._core = FakeCore()
            self.subscriptions: list[object] = []
            self.warnings: list[str] = []

        def create_subscription(self, *args: object) -> object:
            self.subscriptions.append(args)
            return args

        def get_logger(self) -> object:
            return SimpleNamespace(warning=self.warnings.append)

        @staticmethod
        def destroy_node() -> bool:
            return True

    node = create_ros_node(
        BridgeRuntimeConfig(backend="sdk2"),
        base_node_factory=lambda _config: FakeNode(),
        identity_gate_factory=lambda _config: gate,
        low_state_binding_loader=lambda: (None, 10),
    )

    assert node.subscriptions == []
    assert node._robot_identity_gate.require_for_command(is_stop=True) is None
    with pytest.raises(RuntimeError, match="identity unavailable"):
        node._core._live_safety_provider()
    assert node.warnings == [
        "unitree_go/msg/LowState unavailable; Move remains identity-blocked"
    ]
