from __future__ import annotations

from collections.abc import Callable
import json
from pathlib import Path
import time
from types import SimpleNamespace

import pytest

from task_manager.runtime import UnitreeRealRuntime
from task_manager.ros_physical_completion import RosPhysicalCompletionProvider


class _CompletionVerifier:
    def verify(self, payload: dict[str, object]) -> dict[str, object]:
        authority = payload.get("authority")
        assert isinstance(authority, dict)
        return {
            "producer_id": authority["producer_id"],
            "sequence": authority["sequence"],
            "command_id": payload["command_id"],
            "state": payload["state"],
        }


def _signed_bridge_status(
    *, command_id: str, state: str, sequence: int, **details: object
) -> dict[str, object]:
    return {
        "schema": "tfg.go2.command_bridge.status.v1",
        "command_id": command_id,
        "generated_at_ns": time.time_ns(),
        "state": state,
        "api_name": "Move",
        "is_stop": False,
        "evidence": {"result": state},
        "authority": {
            "producer_id": "go2-bridge",
            "sequence": sequence,
            "signature": "test-only",
        },
        **details,
    }


def _runtime(
    *,
    clock: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> UnitreeRealRuntime:
    return UnitreeRealRuntime(
        command_transport="audit_log",
        completion_timeout_s=0.2,
        completion_poll_interval_s=0.05,
        completion_clock=clock,
        completion_sleep=sleep,
    )


def test_physical_completion_exposes_canonical_lifecycle_for_exact_command() -> None:
    events = iter(
        [
            {
                "schema": "tfg.go2.command_bridge.status.v1",
                "command_id": "physical-1",
                "state": "queued",
            },
            {
                "schema": "tfg.go2.command_bridge.status.v1",
                "command_id": "physical-1",
                "state": "dispatching",
            },
            {
                "schema": "tfg.go2.command_bridge.status.v1",
                "command_id": "physical-1",
                "state": "executing",
            },
            {
                **_signed_bridge_status(
                    command_id="physical-1", state="completed", sequence=1
                ),
            },
        ]
    )
    runtime = _runtime(sleep=lambda _seconds: None)

    terminal, history = runtime._wait_for_physical_completion(
        "physical-1", lambda _command_id: next(events)
    )

    assert terminal["state"] == "completed"
    assert [event["state"] for event in history] == [
        "accepted",
        "dispatching",
        "executing",
        "completed",
    ]
    completion = runtime.snapshot()["physical_completion"]
    assert completion["correlation"] == ("exact_command_id_and_signed_envelope_sha256")
    assert completion["states"] == [
        "accepted",
        "dispatching",
        "executing",
        "completed",
        "failed",
        "canceled",
    ]
    assert completion["latest"]["state"] == "completed"


def test_physical_completion_ignores_completed_event_for_different_command() -> None:
    now = {"value": 0.0}

    def advance(seconds: float) -> None:
        now["value"] += seconds

    runtime = _runtime(clock=lambda: now["value"], sleep=advance)

    with pytest.raises(RuntimeError, match="timed out and failed closed"):
        runtime._wait_for_physical_completion(
            "physical-expected",
            lambda _command_id: {
                "schema": "tfg.go2.command_bridge.status.v1",
                "command_id": "physical-other",
                "state": "completed",
            },
        )

    latest = runtime.snapshot()["physical_completion"]["latest"]
    assert latest["command_id"] == "physical-expected"
    assert latest["state"] == "failed"
    assert latest["evidence"]["reason"] == "completion_timeout"


def test_physical_completion_does_not_reuse_stale_exact_id_terminal() -> None:
    now = {"value": 0.0}
    stale = {
        "schema": "tfg.go2.command_bridge.status.v1",
        "command_id": "physical-reused",
        "generated_at_ns": 1,
        "state": "completed",
        "api_name": "Move",
        "is_stop": False,
        "evidence": {"result": "completed"},
        "authority": {"producer_id": "go2-bridge", "sequence": 1},
    }

    def advance(seconds: float) -> None:
        now["value"] += seconds

    runtime = _runtime(clock=lambda: now["value"], sleep=advance)
    baseline = runtime._begin_completion_observation(
        "physical-reused", lambda _command_id: stale
    )

    with pytest.raises(RuntimeError, match="timed out and failed closed"):
        runtime._wait_for_physical_completion(
            "physical-reused",
            lambda _command_id: stale,
            baseline_fingerprint=baseline,
        )

    assert (
        runtime.snapshot()["physical_completion"]["latest"]["evidence"]["reason"]
        == "completion_timeout"
    )


@pytest.mark.parametrize(
    ("payload", "expected_state"),
    [
        (
            _signed_bridge_status(
                command_id="physical-failed",
                state="execution_error",
                sequence=1,
                error="sdk dispatch failed",
            ),
            "failed",
        ),
        (
            _signed_bridge_status(
                command_id="physical-failed",
                state="canceled",
                sequence=2,
                message="operator stop",
            ),
            "canceled",
        ),
    ],
)
def test_physical_completion_fails_closed_on_terminal_non_success(
    payload: dict[str, object], expected_state: str
) -> None:
    runtime = _runtime(sleep=lambda _seconds: None)

    with pytest.raises(RuntimeError, match=f"state={expected_state}"):
        runtime._wait_for_physical_completion(
            "physical-failed", lambda _command_id: payload
        )

    assert (
        runtime.snapshot()["physical_completion"]["latest"]["state"] == expected_state
    )


def test_physical_completion_rejects_signed_terminal_for_wrong_envelope() -> None:
    expected_binding = {
        "command_id": "physical-bound",
        "api_name": "Move",
        "api_id": 1008,
        "is_stop": False,
        "target_profile": "micro_lab",
        "command_set": "go2_sport_mode_2026_06",
        "envelope_sha256": "a" * 64,
    }
    wrong_binding = {**expected_binding, "envelope_sha256": "b" * 64}
    payload = _signed_bridge_status(
        command_id="physical-bound",
        state="completed",
        sequence=1,
        evidence={"command_binding": wrong_binding},
    )
    runtime = _runtime(sleep=lambda _seconds: None)

    with pytest.raises(RuntimeError, match="binding mismatch"):
        runtime._wait_for_physical_completion(
            "physical-bound",
            lambda _command_id: payload,
            expected_command_binding=expected_binding,
        )

    assert (
        runtime.snapshot()["physical_completion"]["latest"]["evidence"]["reason"]
        == "terminal_command_binding_mismatch"
    )


def test_physical_completion_provider_error_fails_closed() -> None:
    runtime = _runtime(sleep=lambda _seconds: None)

    def unavailable(_command_id: str) -> dict[str, object] | None:
        raise RuntimeError("monitor unavailable")

    with pytest.raises(RuntimeError, match="completion source"):
        runtime._wait_for_physical_completion("physical-2", unavailable)

    latest = runtime.snapshot()["physical_completion"]["latest"]
    assert latest["state"] == "failed"
    assert latest["evidence"]["reason"] == "status_source_error"


def test_ros_completion_provider_keeps_terminal_truth_for_exact_command() -> None:
    provider = RosPhysicalCompletionProvider(authority_verifier=_CompletionVerifier())
    completed = (
        '{"schema":"tfg.go2.command_bridge.status.v1",'
        '"command_id":"physical-terminal","state":"completed",'
        f'"generated_at_ns":{time.time_ns()},"api_name":"Move","is_stop":false,'
        '"evidence":{"result":"completed"},'
        '"authority":{"producer_id":"go2-bridge","sequence":1}}'
    )
    stale_progress = (
        '{"schema":"tfg.go2.command_bridge.status.v1",'
        '"command_id":"physical-terminal","state":"dispatching"}'
    )

    provider._handle_message(SimpleNamespace(data=completed))
    provider._handle_message(SimpleNamespace(data=stale_progress))

    assert provider.command_snapshot("physical-terminal") == {
        "schema": "tfg.go2.command_bridge.status.v1",
        "command_id": "physical-terminal",
        "generated_at_ns": json.loads(completed)["generated_at_ns"],
        "state": "completed",
        "api_name": "Move",
        "is_stop": False,
        "evidence": {"result": "completed"},
        "authority": {"producer_id": "go2-bridge", "sequence": 1},
    }


def test_ros_completion_provider_accepts_the_bridge_authority_contract() -> None:
    from go2_bridge.authority import (
        AuthorityKey,
        PhysicalCompletionAuthoritySigner,
        PhysicalCompletionAuthorityVerifier,
    )

    payload = {
        "schema": "tfg.go2.command_bridge.status.v1",
        "command_id": "physical-signed",
        "generated_at_ns": time.time_ns(),
        "state": "completed",
        "api_name": "Move",
        "is_stop": False,
        "evidence": {"result": "completed", "sdk_status": "ok"},
    }
    key = AuthorityKey("completion", "1", b"C" * 32)
    signed = PhysicalCompletionAuthoritySigner(
        key, nonce_factory=lambda: "completion-nonce"
    ).sign(payload, sequence=1)
    provider = RosPhysicalCompletionProvider(
        authority_verifier=PhysicalCompletionAuthorityVerifier(key)
    )

    provider._handle_message(SimpleNamespace(data=json.dumps(signed)))

    assert provider.command_snapshot("physical-signed") == signed


def test_ros_completion_provider_requires_authority_for_terminals_and_rejects_replay() -> (
    None
):
    provider = RosPhysicalCompletionProvider(authority_verifier=_CompletionVerifier())
    provider._handle_message(
        SimpleNamespace(
            data='{"schema":"tfg.go2.command_bridge.status.v1",'
            '"command_id":"physical-observed","state":"executing"}'
        )
    )
    provider._handle_message(
        SimpleNamespace(
            data='{"schema":"tfg.go2.command_bridge.status.v1",'
            '"command_id":"unsigned","state":"completed"}'
        )
    )
    provider._handle_message(
        SimpleNamespace(
            data=json.dumps(
                _signed_bridge_status(
                    command_id="physical-terminal", state="completed", sequence=3
                )
            )
        )
    )
    provider._handle_message(
        SimpleNamespace(
            data=json.dumps(
                _signed_bridge_status(
                    command_id="physical-replay", state="completed", sequence=2
                )
            )
        )
    )

    assert provider.command_snapshot("physical-observed")["state"] == "executing"
    assert provider.command_snapshot("unsigned") is None
    assert provider.command_snapshot("physical-terminal") is not None
    assert provider.command_snapshot("physical-replay") is None


def test_ros_completion_provider_rejects_oversized_and_hri_status_payloads() -> None:
    provider = RosPhysicalCompletionProvider(authority_verifier=_CompletionVerifier())
    provider._handle_message(SimpleNamespace(data="{" + "x" * (64 * 1024) + "}"))
    provider._handle_message(
        SimpleNamespace(
            data='{"schema":"tfg.hri.action_state.v1",'
            '"command_id":"hri-only","phase":"completed"}'
        )
    )

    assert provider.command_snapshot("hri-only") is None


def test_completion_deadline_uses_bounded_scan_and_movement_duration() -> None:
    runtime = _runtime()

    scan_timeout = runtime._completion_timeout_for_record(
        {"parameters": {"bounded": True, "total_duration_s_max": 31.0}}
    )
    move_timeout = runtime._completion_timeout_for_record(
        {"parameters": {"bounded": True, "dx_m": 2.0, "vx": 0.1}}
    )
    capped_timeout = runtime._completion_timeout_for_record(
        {"parameters": {"bounded": True, "total_duration_s_max": 1000.0}}
    )

    assert scan_timeout > 31.0
    assert move_timeout >= 25.0
    assert capped_timeout == 300.0


def test_unavailable_completion_source_blocks_before_ros_publication(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from go2_bridge.authority import AuthorityKey, PhysicalCompletionAuthorityVerifier

    def unavailable(_command_id: str) -> dict[str, object] | None:
        raise RuntimeError("monitor unavailable")

    runtime = UnitreeRealRuntime(
        command_transport="ros2_topic",
        audit_log_path=tmp_path / "commands.jsonl",
        completion_status_provider=unavailable,
        completion_authority_verifier=PhysicalCompletionAuthorityVerifier(
            AuthorityKey("completion-test", "1", b"C" * 32)
        ),
    )
    monkeypatch.setattr(runtime, "_prepare_ros2_record", lambda record: record)
    monkeypatch.setattr(
        runtime,
        "_publish_prepared_ros2_string",
        lambda _record: pytest.fail("must not publish without completion source"),
    )

    with pytest.raises(RuntimeError, match="blocked before ROS publication"):
        runtime._emit_command(
            category="vision",
            action="take_snapshot",
            target="vision",
            parameters={},
            allow_when_not_armed=True,
            command_id="physical-no-source",
        )

    assert (
        runtime.snapshot()["physical_completion"]["latest"]["evidence"]["reason"]
        == "status_source_error"
    )
