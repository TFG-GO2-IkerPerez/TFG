"""FSM del ciclo de vida de ordenes y cola HRI server-side (FASES 1 y 2)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from tests.asgi_client import ASGISyncClient as TestClient

from voice_gateway.app import create_app
from voice_gateway.config import get_settings
from voice_gateway.hri_queue import HriCommandLedger, InvalidTransition


def _ledger_with_executing() -> tuple[HriCommandLedger, int]:
    ledger = HriCommandLedger()
    entry = ledger.record(
        command_id="cmd-1", text="robot, ve a la zona segura", action="go_to_pose"
    )
    return ledger, entry["entry_id"]


def test_runtime_settles_executing_entry_with_linked_action() -> None:
    ledger, entry_id = _ledger_with_executing()
    linked = ledger.settle_from_runtime(
        {
            "phase": "navigating",
            "command_id": "cmd-1",
            "action_id": "sim-000007",
            "message": "Objetivo en curso.",
        }
    )

    settled = ledger.settle_from_runtime(
        {
            "phase": "completed",
            "action_id": "sim-000007",
            "message": "Objetivo alcanzado.",
        }
    )

    assert linked is not None and linked["state"] == "executing"
    assert settled is not None and settled["entry_id"] == entry_id
    assert settled["state"] == "completed"
    assert settled["linked_action_id"] == "sim-000007"


@pytest.mark.parametrize(
    "from_state,to_state",
    [
        ("executing", "previewed"),
        ("completed", "executing"),
        ("blocked", "executing"),
        ("emergency_cleared", "executing"),
    ],
)
def test_prohibited_transitions_raise(from_state: str, to_state: str) -> None:
    ledger = HriCommandLedger()
    entry = ledger.record(
        command_id="cmd-x", text="x", action="go_to_pose", state="executing"
    )
    if from_state != "executing":
        ledger.settle_from_runtime(
            {
                "phase": {
                    "completed": "completed",
                    "blocked": "blocked",
                    "emergency_cleared": "emergency_stopped",
                }[from_state],
                "message": "fin",
            }
        )
    with pytest.raises(InvalidTransition):
        ledger.transition(entry["entry_id"], to_state)


def test_executing_entry_cannot_be_canceled_from_queue() -> None:
    ledger, entry_id = _ledger_with_executing()
    with pytest.raises(InvalidTransition):
        ledger.cancel(entry_id)


def test_rejected_entries_reoffer_but_never_autoexecute() -> None:
    ledger = HriCommandLedger()
    entry = ledger.record(
        command_id="cmd-2",
        text="robot, avanza",
        action="move_forward",
        state="rejected_runtime_busy",
        reason="runtime ocupado",
    )

    offered = ledger.reoffer_after_busy()

    assert [e["entry_id"] for e in offered] == [entry["entry_id"]]
    assert offered[0]["state"] == "queued_after_busy"
    # La reoferta queda en cola: no existe ninguna via que la ejecute sola.
    assert "executing" not in {e["state"] for e in ledger.snapshot()}


def test_clear_settled_keeps_active_entries() -> None:
    ledger, _ = _ledger_with_executing()
    ledger.record(command_id="cmd-3", text="x", action="stop", state="completed")

    removed = ledger.clear_settled()

    states = {e["state"] for e in ledger.snapshot()}
    assert removed == 1
    assert states == {"executing"}


def _client(tmp_path: Path) -> TestClient:
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
    )
    return TestClient(create_app(settings))


def test_queue_endpoints_track_reject_reoffer_and_cancel(tmp_path: Path) -> None:
    client = _client(tmp_path)
    store = client.app.state.runtime_action_store

    ok = client.post(
        "/api/text-command", json={"text": "robot, estado", "auto_confirm": True}
    )
    assert ok.status_code == 200

    store.update(
        {
            "action_id": "queue-runtime-action",
            "command_id": "queue-runtime-command",
            "phase": "navigating",
            "action": "go_to_pose",
        }
    )
    rejected = client.post(
        "/api/text-command",
        json={"text": "robot, avanza medio metro", "auto_confirm": True},
    )
    assert rejected.status_code == 409

    store.update(
        {
            "action_id": "queue-runtime-action",
            "command_id": "queue-runtime-command",
            "phase": "completed",
            "action": "go_to_pose",
        }
    )

    payload = client.get("/api/hri/queue").json()
    states = {entry["text"]: entry["state"] for entry in payload["entries"]}
    assert states["robot, estado"] == "completed"
    assert states["robot, avanza medio metro"] == "queued_after_busy"

    queued = next(e for e in payload["entries"] if e["state"] == "queued_after_busy")
    canceled = client.post(
        "/api/hri/queue/cancel", json={"entry_id": queued["entry_id"]}
    )
    assert canceled.status_code == 200
    assert canceled.json()["entry"]["state"] == "canceled"

    cleared = client.post("/api/hri/queue/clear").json()
    assert cleared["removed"] >= 2


def test_runtime_settles_by_exact_command_id_over_recency() -> None:
    """FASE 7: con command_id presente la correlacion es exacta, no temporal."""
    ledger = HriCommandLedger()
    older = ledger.record(
        command_id="cmd-old", text="robot, patrulla", action="patrol_route"
    )
    ledger.record(
        command_id="cmd-new",
        text="robot, aborta emergencia",
        action="emergency_abort_to_safe_zone",
    )

    settled = ledger.settle_from_runtime(
        {
            "phase": "completed",
            "command_id": "cmd-old",
            "action_id": "sim-000042",
            "message": "Patrulla cerrada.",
        }
    )

    assert settled is not None and settled["command_id"] == "cmd-old"
    assert settled["entry_id"] == older["entry_id"]
    states = {e["command_id"]: e["state"] for e in ledger.snapshot()}
    assert states["cmd-old"] == "completed"
    assert states["cmd-new"] == "executing"


def test_foreign_explicit_command_id_never_uses_recency_fallback() -> None:
    ledger = HriCommandLedger()
    ledger.record(command_id="cmd-local", text="robot, avanza", action="move_forward")

    settled = ledger.settle_from_runtime(
        {
            "phase": "completed",
            "command_id": "foreign-stop",
            "action_id": "foreign-1",
            "message": "Evento ajeno.",
        }
    )

    assert settled is None
    assert ledger.snapshot()[0]["state"] == "executing"


def test_foreign_explicit_action_id_never_uses_recency_fallback() -> None:
    ledger = HriCommandLedger()
    ledger.record(command_id="cmd-local", text="robot, avanza", action="move_forward")

    settled = ledger.settle_from_runtime(
        {
            "phase": "completed",
            "action_id": "foreign-action",
            "message": "Evento ajeno.",
        }
    )

    assert settled is None
    assert ledger.snapshot()[0]["state"] == "executing"


def test_action_id_settles_the_command_linked_during_active_phase() -> None:
    ledger = HriCommandLedger()
    older = ledger.record(
        command_id="cmd-old", text="robot, patrulla", action="patrol_route"
    )
    ledger.record(command_id="cmd-new", text="robot, vuelve", action="return_home")
    ledger.settle_from_runtime(
        {
            "phase": "navigating",
            "command_id": "cmd-old",
            "action_id": "action-old",
        }
    )

    settled = ledger.settle_from_runtime(
        {
            "phase": "completed",
            "action_id": "action-old",
            "message": "Patrulla cerrada.",
        }
    )

    assert settled is not None and settled["entry_id"] == older["entry_id"]
    states = {entry["command_id"]: entry["state"] for entry in ledger.snapshot()}
    assert states == {"cmd-old": "completed", "cmd-new": "executing"}


def test_bridge_failure_settles_only_matching_executing_command() -> None:
    ledger = HriCommandLedger()
    ledger.record(command_id="cmd-a", text="avanza", action="move_forward")
    ledger.record(command_id="cmd-b", text="gira", action="turn_left")

    settled = ledger.settle_from_bridge(
        {
            "command_id": "cmd-a",
            "state": "execution_error",
            "error": "SDK rejected",
        }
    )

    assert settled is not None and settled["state"] == "failed"
    states = {entry["command_id"]: entry["state"] for entry in ledger.snapshot()}
    assert states == {"cmd-a": "failed", "cmd-b": "executing"}
    assert (
        ledger.settle_from_bridge({"command_id": "foreign", "state": "execution_error"})
        is None
    )
