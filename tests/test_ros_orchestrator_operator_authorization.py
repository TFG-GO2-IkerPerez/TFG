from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import sys
from types import ModuleType
from types import SimpleNamespace

import pytest

try:
    from std_msgs.msg import String as _RosString  # noqa: F401
except ImportError:
    std_msgs_module = ModuleType("std_msgs")
    std_msgs_msg_module = ModuleType("std_msgs.msg")

    class _String:
        def __init__(self, *, data: str = "") -> None:
            self.data = data

    std_msgs_msg_module.String = _String
    std_msgs_module.msg = std_msgs_msg_module
    sys.modules.setdefault("std_msgs", std_msgs_module)
    sys.modules.setdefault("std_msgs.msg", std_msgs_msg_module)

from go2_bridge.authority import AuthorityKey
from go2_bridge.operator_authorization import (
    OperatorAuthorizationSigner,
    OperatorAuthorizationVerifier,
)
from intent_parser import CommandAction, CommandTarget, HighLevelCommand
from safety_supervisor import SafetyDecision
from task_manager.manager import CommandOutcome
from task_manager.ros_orchestrator import (
    MAX_OPERATOR_AUTHORIZATION_JSON_BYTES,
    OPERATOR_AUTHORIZATION_REQUIRED_REASON,
    TargetResolution,
    VoiceOrchestratorNode,
    load_operator_authorization_verifier,
    parse_operator_authorization_json,
)


NOW = datetime(2026, 7, 14, 12, 0, tzinfo=timezone.utc)
PROFILE = "HARDWARE_MICRO_LAB"
KEY = AuthorityKey("operator-active", "1", b"A" * 32)
ROTATED_KEY = AuthorityKey("operator-rotated", "2", b"B" * 32)
FINAL_PARAMETERS = {
    "requested_speed": "slow",
    "object_id": "ball-blue-1",
    "target_name": "ball-blue-1",
    "object_class": "ball",
    "color": "blue",
    "perception_source": "depth_tf",
    "perception_confidence": 0.97,
    "perception_validated": True,
    "x_m": 1.25,
    "y_m": -0.4,
    "yaw_deg": 15.0,
    "approach_goal": {"x_m": 0.9, "y_m": -0.3, "yaw_deg": 15.0},
}


class _RecordingPublisher:
    def __init__(self) -> None:
        self.messages: list[object] = []

    def publish(self, message: object) -> None:
        self.messages.append(message)


class _SafetySupervisor:
    def __init__(self, *, requires_confirmation: bool = True) -> None:
        self.decision = SafetyDecision(
            allowed=True,
            requires_confirmation=requires_confirmation,
            required_confirmations=2 if requires_confirmation else 0,
            safety_level="confirm" if requires_confirmation else "ok",
        )
        self.commands: list[HighLevelCommand] = []

    def evaluate(self, command: HighLevelCommand) -> SafetyDecision:
        self.commands.append(command)
        return self.decision


class _RecordingManager:
    def __init__(self, *, requires_confirmation: bool = True) -> None:
        self.state = "idle"
        self.last_outcome: CommandOutcome | None = None
        self.safety_supervisor = _SafetySupervisor(
            requires_confirmation=requires_confirmation
        )
        self.calls: list[tuple[HighLevelCommand, bool, int | None]] = []

    def handle_command(
        self,
        command: HighLevelCommand,
        *,
        auto_confirm: bool,
        confirmation_count: int | None,
    ) -> CommandOutcome:
        self.calls.append((command, auto_confirm, confirmation_count))
        decision = self.safety_supervisor.decision
        outcome = CommandOutcome(
            accepted=True,
            executed=False,
            requires_confirmation=False,
            required_confirmations=(2 if decision.requires_confirmation else 0),
            confirmations_provided=int(confirmation_count or 0),
            state_before=self.state,
            state_after=self.state,
            safety=SafetyDecision(allowed=True),
        )
        self.last_outcome = outcome
        return outcome

    def snapshot(self) -> dict[str, object]:
        return {"state": self.state}


def _semantic_command(
    *,
    action: CommandAction = CommandAction.FIND_VISUAL_TARGET,
    target: CommandTarget = CommandTarget.TASK,
) -> HighLevelCommand:
    return HighLevelCommand(
        raw_text="busca la pelota azul",
        normalized_text="busca la pelota azul",
        action=action,
        target=target,
        parameters={
            "requested_speed": "slow",
            "object_id": "client-value",
            "object_class": "ball",
            "color": "blue",
        },
        confidence=0.98,
        source="test",
    )


def _copy_command(command: HighLevelCommand, *, source: str) -> HighLevelCommand:
    if hasattr(command, "model_copy"):
        return command.model_copy(deep=True, update={"source": source})
    return command.copy(deep=True, update={"source": source})


def _node(
    *,
    command: HighLevelCommand | None = None,
    target_mode: str = PROFILE,
    requires_confirmation: bool = True,
    verifier: object | None = None,
) -> VoiceOrchestratorNode:
    template = command or _semantic_command()
    node = VoiceOrchestratorNode.__new__(VoiceOrchestratorNode)
    node.parser = SimpleNamespace(
        parse=lambda _text, *, source: _copy_command(template, source=source)
    )
    node.task_manager = _RecordingManager(requires_confirmation=requires_confirmation)
    node.target_mode = target_mode
    node._operator_authorization_verifier = verifier
    node._operator_authorization_error = (
        None if verifier is not None else "operator_authority_unavailable"
    )
    node._resolve_command_target = lambda _command, selectors: (
        TargetResolution(parameters=deepcopy(FINAL_PARAMETERS))
        if selectors.get("object_id") == "ball-blue-1"
        and template.action == CommandAction.FIND_VISUAL_TARGET
        else TargetResolution(parameters={})
    )
    node.command_publisher = _RecordingPublisher()
    node.result_publisher = _RecordingPublisher()
    node.status_publisher = _RecordingPublisher()
    node._outcome_to_msg = lambda outcome, **_kwargs: outcome
    return node


def _request(
    authorization: dict[str, object] | None = None,
    *,
    command_id: str = "command-operator-1",
    auto_confirm: bool = True,
    confirmation_count: int = 99,
) -> SimpleNamespace:
    return SimpleNamespace(
        text="busca la pelota azul",
        source="test",
        command_id=command_id,
        parameter_overrides_json=json.dumps({"object_id": "ball-blue-1"}),
        operator_authorization_json=(
            json.dumps(
                authorization,
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            )
            if authorization is not None
            else ""
        ),
        auto_confirm=auto_confirm,
        confirmation_count=confirmation_count,
    )


def _signed_authorization(
    *,
    key: AuthorityKey = KEY,
    clock: datetime = NOW,
    command_id: str = "command-operator-1",
    action: str = CommandAction.FIND_VISUAL_TARGET.value,
    target: str = CommandTarget.TASK.value,
    parameters: dict[str, object] | None = None,
    target_profile: str = PROFILE,
) -> dict[str, object]:
    return OperatorAuthorizationSigner(
        key,
        utc_clock=lambda: clock,
        token_factory=lambda: "authorization-operator-1",
    ).sign(
        challenge_id="challenge-operator-1",
        command_id=command_id,
        action=action,
        target=target,
        parameters=parameters if parameters is not None else FINAL_PARAMETERS,
        target_profile=target_profile,
        confirmation_count=2,
    )


@pytest.mark.parametrize(
    "raw_json",
    [
        "",
        "{",
        "[]",
        '{"signature":NaN}',
        '{"signature":Infinity}',
        '{"command":{"parameters":{"x":1,"x":2}}}',
    ],
)
def test_operator_authorization_json_parser_is_strict(raw_json: str) -> None:
    with pytest.raises(ValueError):
        parse_operator_authorization_json(raw_json)


def test_operator_authorization_json_parser_is_bounded() -> None:
    raw_json = '{"padding":"' + ("x" * MAX_OPERATOR_AUTHORIZATION_JSON_BYTES) + '"}'

    with pytest.raises(ValueError, match="too large"):
        parse_operator_authorization_json(raw_json)


def test_operator_verifier_loader_uses_command_authority_keys_and_sanitizes_errors() -> (
    None
):
    verifier, error = load_operator_authorization_verifier(
        {
            "TFG_GO2_AUTHORITY_KEY": "K" * 32,
            "TFG_GO2_AUTHORITY_KEY_ID": "operator-active",
            "TFG_GO2_AUTHORITY_KEY_VERSION": "1",
        }
    )
    missing, missing_error = load_operator_authorization_verifier(
        {"TFG_GO2_AUTHORITY_KEY": "secret-that-must-not-leak"}
    )

    assert isinstance(verifier, OperatorAuthorizationVerifier)
    assert error is None
    assert missing is None
    assert missing_error == "operator_authority_unavailable"
    assert "secret-that-must-not-leak" not in missing_error


def test_valid_rotated_proof_binds_final_command_after_authoritative_overrides() -> (
    None
):
    proof = _signed_authorization(key=ROTATED_KEY)
    node = _node(
        verifier=OperatorAuthorizationVerifier(
            (KEY, ROTATED_KEY), utc_clock=lambda: NOW
        )
    )

    response = node._handle_submit_high_level_command(
        _request(proof), SimpleNamespace()
    )

    manager = node.task_manager
    assert len(manager.calls) == 1
    command, auto_confirm, confirmation_count = manager.calls[0]
    assert command.command_id == "command-operator-1"
    assert command.action is CommandAction.FIND_VISUAL_TARGET
    assert command.target is CommandTarget.TASK
    assert command.parameters == FINAL_PARAMETERS
    assert command.operator_authorization == proof
    assert auto_confirm is False
    assert confirmation_count == 2
    assert response.accepted is True
    assert response.confirmations_provided == 2


@pytest.mark.parametrize(
    "proof_factory",
    [
        pytest.param(lambda: None, id="missing"),
        pytest.param(
            lambda: {**_signed_authorization(), "signature": "0" * 64},
            id="tampered-signature",
        ),
        pytest.param(
            lambda: _signed_authorization(clock=NOW - timedelta(seconds=31)),
            id="stale",
        ),
        pytest.param(
            lambda: _signed_authorization(target_profile="HARDWARE_FULL_LAB"),
            id="profile-mismatch",
        ),
        pytest.param(
            lambda: _signed_authorization(parameters={**FINAL_PARAMETERS, "x_m": 9.0}),
            id="parameter-mismatch",
        ),
        pytest.param(
            lambda: _signed_authorization(action=CommandAction.MOVE_FORWARD.value),
            id="action-mismatch",
        ),
        pytest.param(
            lambda: _signed_authorization(target=CommandTarget.BASE.value),
            id="target-mismatch",
        ),
        pytest.param(
            lambda: _signed_authorization(command_id="different-command"),
            id="command-id-mismatch",
        ),
    ],
)
def test_invalid_hardware_proof_is_rejected_before_task_manager(
    proof_factory,
) -> None:
    proof = proof_factory()
    node = _node(verifier=OperatorAuthorizationVerifier(KEY, utc_clock=lambda: NOW))

    response = node._handle_submit_high_level_command(
        _request(proof), SimpleNamespace()
    )

    assert node.task_manager.calls == []
    assert node.command_publisher.messages == []
    assert response.accepted is False
    assert response.executed is False
    assert response.requires_confirmation is True
    assert response.required_confirmations == 2
    assert response.confirmations_provided == 0
    assert response.message == OPERATOR_AUTHORIZATION_REQUIRED_REASON


def test_unavailable_verifier_rejects_proof_without_leaking_configuration() -> None:
    node = _node(verifier=None)

    response = node._handle_submit_high_level_command(
        _request(_signed_authorization()), SimpleNamespace()
    )

    assert node.task_manager.calls == []
    assert response.message == OPERATOR_AUTHORIZATION_REQUIRED_REASON
    assert "authority" not in response.message.lower()


@pytest.mark.parametrize(
    ("action", "target"),
    [
        (CommandAction.STOP, CommandTarget.SYSTEM),
        (CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE, CommandTarget.SYSTEM),
    ],
)
def test_stop_and_emergency_bypass_operator_proof_immediately(
    action: CommandAction,
    target: CommandTarget,
) -> None:
    node = _node(
        command=_semantic_command(action=action, target=target),
        verifier=None,
    )
    request = _request(None)
    request.operator_authorization_json = "{not-json"

    response = node._handle_submit_high_level_command(request, SimpleNamespace())

    assert len(node.task_manager.calls) == 1
    command, auto_confirm, confirmation_count = node.task_manager.calls[0]
    assert command.action is action
    assert command.operator_authorization is None
    assert auto_confirm is False
    assert confirmation_count is None
    assert response.accepted is True


def test_simulation_preserves_request_confirmation_behavior_without_proof() -> None:
    node = _node(target_mode="SIMULATION", verifier=None)
    request = _request(None, auto_confirm=True, confirmation_count=7)

    response = node._handle_submit_high_level_command(request, SimpleNamespace())

    assert len(node.task_manager.calls) == 1
    command, auto_confirm, confirmation_count = node.task_manager.calls[0]
    assert command.operator_authorization is None
    assert auto_confirm is True
    assert confirmation_count == 7
    assert response.confirmations_provided == 7
