from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from go2_bridge.action_state_adapter import (
    ACTION_STATE_EVIDENCE_CONTRACT,
    ACTION_STATE_SOURCE,
    ACTION_STATE_TOPIC,
    BRIDGE_STATUS_TOPIC,
    AuthenticatedGo2ActionStateAdapter,
    command_binding_for_envelope,
)
from go2_bridge.authority import (
    AuthorityKey,
    EnvelopeAuthoritySigner,
    EnvelopeAuthorityVerifier,
    PhysicalCompletionAuthoritySigner,
    PhysicalCompletionAuthorityVerifier,
)
from go2_bridge.command_bridge import build_authenticated_terminal_status
from go2_bridge.envelope_translator import GO2_BRIDGE_TOPIC
from go2_bridge.physical_completion import COMPLETION_PREDICATE


NOW = datetime(2026, 7, 16, 12, 0, 0, tzinfo=timezone.utc)
NOW_NS = int(NOW.timestamp()) * 1_000_000_000
KEY = AuthorityKey("runtime", "1", b"A" * 32)
COMMAND_PRODUCER = "task-manager"
ROBOT_IDENTITY = "sha256:" + "a" * 64


def _adapter() -> AuthenticatedGo2ActionStateAdapter:
    return AuthenticatedGo2ActionStateAdapter(
        command_verifier=EnvelopeAuthorityVerifier(
            KEY,
            expected_producer_id=COMMAND_PRODUCER,
            utc_clock=lambda: NOW,
        ),
        completion_verifier=PhysicalCompletionAuthorityVerifier(
            KEY,
            utc_clock=lambda: NOW,
            max_age_s=30.0,
            max_future_skew_s=1.0,
        ),
    )


def _signed_command(
    *,
    command_id: str = "command-1",
    producer_id: str = COMMAND_PRODUCER,
    robot_identity: str | None = ROBOT_IDENTITY,
) -> dict[str, object]:
    envelope: dict[str, object] = {
        "schema": "tfg.go2.real_command.v1",
        "timestamp": NOW.isoformat(),
        "command_id": command_id,
        "mode": "hardware",
        "category": "locomotion",
        "action": "move_forward",
        "target": "base",
        "parameters": {"distance_m": 0.1},
        "transport": "ros2_topic",
        "topic": GO2_BRIDGE_TOPIC,
        "msg_type": "std_msgs/msg/String",
        "armed_flags": {
            "motion": True,
            "navigation": False,
            "arm": False,
            "full": False,
        },
        "vendor_routing": {
            "transport": "sport_api",
            "topic": "/api/sport/request",
            "api_name": "Move",
            "api_id": 1008,
            "is_stop": False,
            "profile": "micro_lab",
            "command_set": "go2_sport_mode_2026_06",
            "command_set_approval": {
                "robot": (
                    {"identity": robot_identity} if robot_identity is not None else {}
                )
            },
        },
    }
    return EnvelopeAuthoritySigner(
        KEY,
        producer_id=producer_id,
        nonce_factory=lambda: f"command-nonce-{command_id}",
        utc_clock=lambda: NOW,
    ).sign(envelope)


def _physical_completion(command_id: str) -> dict[str, object]:
    return {
        "predicate": COMPLETION_PREDICATE,
        "command_id": command_id,
        "command_kind": "relative_move",
        "calibration_id": "calibration-1",
        "calibration_evidence_sha256": "b" * 64,
        "robot_identity": ROBOT_IDENTITY,
        "authority_sequence_start": 10,
        "authority_sequence_end": 14,
        "source_stamp_start_ns": NOW_NS - 400_000_000,
        "source_stamp_end_ns": NOW_NS - 100_000_000,
        "frame_id": "odom",
        "child_frame_id": "base_link",
        "stationary_sample_count": 3,
    }


def _signed_terminal(
    command: dict[str, object],
    *,
    state: str = "completed",
    sequence: int = 1,
    producer_id: str = "go2-command-bridge",
    command_binding: dict[str, object] | None = None,
    include_physical_completion: bool = True,
    reason: str | None = None,
    generated_at_ns: int = NOW_NS,
) -> dict[str, object]:
    command_id = str(command["command_id"])
    event: dict[str, object] = {
        "schema": "tfg.go2.command_bridge.status.v1",
        "timestamp": NOW.isoformat(),
        "command_id": command_id,
        "state": state,
        "api_name": "Move",
        "is_stop": False,
        "command_binding": (
            command_binding
            if command_binding is not None
            else command_binding_for_envelope(command)
        ),
        "executed_steps": 1,
    }
    if state == "completed" and include_physical_completion:
        event["physical_completion"] = _physical_completion(command_id)
    if reason is not None:
        event["reason"] = reason
    signer = PhysicalCompletionAuthoritySigner(
        KEY,
        producer_id=producer_id,
        nonce_factory=lambda: f"terminal-nonce-{sequence}",
        utc_clock=lambda: NOW,
    )
    return build_authenticated_terminal_status(
        event,
        signer=signer,
        sequence=sequence,
        generated_at_ns=generated_at_ns,
    )


def test_completed_requires_all_authenticated_correlated_physical_evidence() -> None:
    adapter = _adapter()
    command = _signed_command()

    assert adapter.observe_command(command) is True
    state = adapter.action_state_from_status(_signed_terminal(command))

    assert state is not None
    assert state["schema"] == "tfg.hri.action_state.v1"
    assert state["action_id"] == "command-1"
    assert state["command_id"] == "command-1"
    assert state["action"] == "move_forward"
    assert state["target"] == "base"
    assert state["phase"] == "completed"
    assert "terminado" in str(state["public_message"]).lower()
    assert "go2" not in str(state["public_message"]).lower()
    assert state["source"] == ACTION_STATE_SOURCE
    assert state["started_at"] == NOW.isoformat()
    assert state["updated_at"] == NOW.isoformat(timespec="microseconds")
    extra = state["extra"]
    assert isinstance(extra, dict)
    assert extra["evidence_contract"] == ACTION_STATE_EVIDENCE_CONTRACT
    assert extra["read_only"] is True
    assert extra["control_capable"] is False
    assert extra["robot_identity"] == ROBOT_IDENTITY
    assert extra["command_binding"] == command_binding_for_envelope(command)
    assert extra["command_authority"]["producer_id"] == COMMAND_PRODUCER
    assert extra["bridge_authority"]["producer_id"] == "go2-command-bridge"
    assert extra["physical_completion"]["predicate"] == COMPLETION_PREDICATE
    assert adapter.status()["published_states"] == 1
    assert adapter.status()["pending_correlations"] == 0


def test_invalid_terminal_does_not_consume_command_correlation() -> None:
    adapter = _adapter()
    command = _signed_command()

    assert adapter.observe_command(command) is True
    assert (
        adapter.action_state_from_status(
            _signed_terminal(
                command,
                sequence=1,
                include_physical_completion=False,
            )
        )
        is None
    )
    assert adapter.status()["pending_correlations"] == 1

    state = adapter.action_state_from_status(
        _signed_terminal(command, sequence=2, generated_at_ns=NOW_NS + 1)
    )

    assert state is not None
    assert state["phase"] == "completed"
    assert adapter.status()["pending_correlations"] == 0


def test_authenticated_command_projects_truthful_non_terminal_state() -> None:
    adapter = _adapter()
    command = _signed_command(command_id="command-accepted")

    state = adapter.action_state_from_command(command)

    assert state is not None
    assert state["action_id"] == "command-accepted"
    assert state["command_id"] == "command-accepted"
    assert state["phase"] == "accepted"
    assert state["can_accept_normal_command"] is False
    assert "completed" not in str(state["message"]).lower()
    assert "recibido" in str(state["public_message"]).lower()
    assert "terminado" not in str(state["public_message"]).lower()
    assert state["extra"]["completion_pending"] is True
    assert adapter.status()["pending_correlations"] == 1
    assert adapter.status()["published_states"] == 1


@pytest.mark.parametrize(
    ("state", "reason", "expected_phase"),
    [
        ("execution_error", None, "failed"),
        ("stop_failed", "execution_error", "failed"),
        ("interrupted_by_stop", None, "canceled"),
        ("canceled_by_shutdown", None, "canceled"),
        ("stop_executed", "interrupt", "canceled"),
    ],
)
def test_authenticated_terminal_failures_and_cancellations_are_conservative(
    state: str, reason: str | None, expected_phase: str
) -> None:
    adapter = _adapter()
    command = _signed_command(command_id=f"command-{state}")
    assert adapter.observe_command(command)

    projected = adapter.action_state_from_status(
        _signed_terminal(
            command,
            state=state,
            include_physical_completion=False,
            reason=reason,
        )
    )

    assert projected is not None
    assert projected["phase"] == expected_phase
    assert projected["phase"] != "completed"


def test_ready_or_bridge_health_can_never_become_completion() -> None:
    adapter = _adapter()
    ready = {
        "schema": "tfg.go2.command_bridge.status.v1",
        "state": "ready",
        "backend": "sdk2",
        "armed": True,
        "publisher": {"connected": True, "sent_count": 99},
        "physical_completion": {"configured": True, "last_error": None},
    }

    assert adapter.action_state_from_status(ready) is None
    status = adapter.status()
    assert status["published_states"] == 0
    assert status["last_error"] == "terminal_signature_or_identity_invalid"


def test_unsigned_wrong_identity_and_missing_correlation_fail_closed() -> None:
    command = _signed_command()

    unsigned_adapter = _adapter()
    assert unsigned_adapter.observe_command(command)
    unsigned = _signed_terminal(command)
    unsigned.pop("authority")
    assert unsigned_adapter.action_state_from_status(unsigned) is None

    wrong_identity_adapter = _adapter()
    assert wrong_identity_adapter.observe_command(command)
    wrong_identity = _signed_terminal(command, producer_id="not-the-go2-bridge")
    assert wrong_identity_adapter.action_state_from_status(wrong_identity) is None

    uncorrelated_adapter = _adapter()
    assert (
        uncorrelated_adapter.action_state_from_status(_signed_terminal(command)) is None
    )
    assert uncorrelated_adapter.status()["last_error"] == "terminal_correlation_missing"


def test_command_signature_producer_and_robot_identity_are_mandatory() -> None:
    unsigned = _signed_command()
    unsigned.pop("authority")
    assert _adapter().observe_command(unsigned) is False

    wrong_producer = _signed_command(producer_id="untrusted-runtime")
    assert _adapter().observe_command(wrong_producer) is False

    no_robot_identity = _signed_command(robot_identity=None)
    adapter = _adapter()
    assert adapter.observe_command(no_robot_identity) is False
    assert adapter.status()["pending_correlations"] == 0


def test_mismatched_binding_or_missing_physical_proof_never_completes() -> None:
    binding_adapter = _adapter()
    command = _signed_command(command_id="command-binding")
    assert binding_adapter.observe_command(command)
    mismatched = command_binding_for_envelope(command)
    mismatched["envelope_sha256"] = "0" * 64
    assert (
        binding_adapter.action_state_from_status(
            _signed_terminal(command, command_binding=mismatched)
        )
        is None
    )

    proof_adapter = _adapter()
    command = _signed_command(command_id="command-no-proof")
    assert proof_adapter.observe_command(command)
    assert (
        proof_adapter.action_state_from_status(
            _signed_terminal(command, include_physical_completion=False)
        )
        is None
    )
    assert proof_adapter.status()["published_states"] == 0


def test_priority_stop_dispatch_is_not_promoted_to_completion() -> None:
    adapter = _adapter()
    command = _signed_command(command_id="command-dispatch-only")
    assert adapter.observe_command(command)

    assert (
        adapter.action_state_from_status(
            _signed_terminal(
                command,
                state="priority_stop_dispatched",
                include_physical_completion=False,
            )
        )
        is None
    )
    assert adapter.status()["published_states"] == 0
    assert adapter.status()["pending_correlations"] == 1
    assert (
        adapter.status()["last_error"] == "terminal_state_does_not_prove_action_outcome"
    )

    state = adapter.action_state_from_status(
        _signed_terminal(
            command,
            state="stop_executed",
            sequence=2,
            include_physical_completion=False,
            reason="operator_stop",
            generated_at_ns=NOW_NS + 1,
        )
    )
    assert state is not None
    assert state["phase"] == "canceled"
    assert adapter.status()["pending_correlations"] == 0
    assert adapter.status()["last_error"] is None


def test_duplicate_json_keys_are_rejected_before_correlation() -> None:
    adapter = _adapter()
    raw = '{"schema":"tfg.go2.real_command.v1","schema":"duplicate"}'

    assert adapter.observe_command_raw(raw) is False
    assert adapter.status()["pending_correlations"] == 0


@dataclass
class _FakeString:
    data: str


class _FakePublisher:
    def __init__(self, qos: object) -> None:
        self.qos = qos
        self.messages: list[object] = []

    def publish(self, message: object) -> None:
        self.messages.append(message)


class _FakeLogger:
    def info(self, _message: str) -> None:
        return None


def _fake_node_bindings() -> tuple[object, type]:
    node_module = importlib.import_module("go2_bridge.action_state_adapter_node")
    input_qos = object()
    output_qos = object()

    class FakeNode:
        def __init__(self, _name: str) -> None:
            self.parameters: dict[str, object] = {}
            self.publishers: dict[str, _FakePublisher] = {}
            self.subscriptions: dict[str, object] = {}
            self.subscription_qos: dict[str, object] = {}
            self.logger = _FakeLogger()

        def declare_parameter(self, name: str, default: object) -> None:
            self.parameters[name] = default

        def get_parameter(self, name: str) -> SimpleNamespace:
            return SimpleNamespace(value=self.parameters[name])

        def create_publisher(
            self, _message_type: type, topic: str, qos: object
        ) -> _FakePublisher:
            publisher = _FakePublisher(qos)
            self.publishers[topic] = publisher
            return publisher

        def create_subscription(
            self,
            _message_type: type,
            topic: str,
            callback: object,
            qos: object,
        ) -> object:
            self.subscriptions[topic] = callback
            self.subscription_qos[topic] = qos
            return callback

        def get_logger(self) -> _FakeLogger:
            return self.logger

    bindings = node_module._RosBindings(
        rclpy=SimpleNamespace(),
        node_type=FakeNode,
        input_qos=input_qos,
        output_qos=output_qos,
        string_type=_FakeString,
    )
    return bindings, node_module.build_node_type


def test_ros_node_has_only_evidence_inputs_and_action_state_output() -> None:
    adapter = _adapter()
    bindings, build_node_type = _fake_node_bindings()
    node = build_node_type(bindings, adapter=adapter)()

    assert node.target_mode == "HARDWARE_SAFE_LAB"
    assert node.read_only is True
    assert node.control_capable is False
    assert set(node.subscriptions) == {GO2_BRIDGE_TOPIC, BRIDGE_STATUS_TOPIC}
    assert set(node.publishers) == {ACTION_STATE_TOPIC}
    assert node.publishers[ACTION_STATE_TOPIC].qos is bindings.output_qos
    assert all(qos is bindings.input_qos for qos in node.subscription_qos.values())
    assert not hasattr(node, "create_timer")

    command = _signed_command(command_id="command-node")
    node.subscriptions[GO2_BRIDGE_TOPIC](_FakeString(json.dumps(command)))
    messages = node.publishers[ACTION_STATE_TOPIC].messages
    assert len(messages) == 1
    accepted = json.loads(messages[0].data)
    assert accepted["phase"] == "accepted"
    assert accepted["can_accept_normal_command"] is False
    node.subscriptions[BRIDGE_STATUS_TOPIC](
        _FakeString(json.dumps(_signed_terminal(command)))
    )
    assert len(messages) == 2
    assert json.loads(messages[1].data)["phase"] == "completed"

    node.subscriptions[BRIDGE_STATUS_TOPIC](
        _FakeString(
            json.dumps(
                {
                    "schema": "tfg.go2.command_bridge.status.v1",
                    "state": "ready",
                    "publisher": {"connected": True},
                }
            )
        )
    )
    assert len(messages) == 2


def test_safe_lab_launch_is_observational_and_starts_no_command_bridge() -> None:
    launch_path = (
        Path(__file__).parents[1] / "launch/go2_action_state_adapter.launch.py"
    )
    source = launch_path.read_text(encoding="utf-8")

    assert (
        'DeclareLaunchArgument("target_mode", default_value="HARDWARE_SAFE_LAB")'
        in source
    )
    assert 'executable="go2_action_state_adapter"' in source
    assert 'default_value="/tfg/hri/action_state"' in source
    assert source.count("Node(") == 1
    assert "go2_command_bridge" not in source
    assert "unitree_sdk2py" not in source
    assert "Sdk2" not in source
