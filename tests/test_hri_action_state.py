from mock_hw.action_state import action_state_payload
from mock_hw.turtlebot_sim_adapter import command_payload_from_execution_result
from voice_gateway.runtime_events import (
    RuntimeActionStateMonitor,
    RuntimeActionStateStore,
    normalize_runtime_state,
)


class _StringMsg:
    def __init__(self, data: str) -> None:
        self.data = data


def test_action_state_payload_blocks_normal_commands_during_navigation() -> None:
    payload = action_state_payload(
        action_id="sim-000001",
        action="go_to_pose",
        target="charging_station",
        phase="navigating",
        message="Objetivo aceptado; Nav2 esta navegando.",
        goal_label="Zona de carga",
    )

    assert payload["schema"] == "tfg.hri.action_state.v1"
    assert payload["phase"] == "navigating"
    assert payload["can_accept_normal_command"] is False
    assert "stop" in payload["allowed_priority_commands"]


def test_action_state_payload_allows_new_commands_after_completion() -> None:
    payload = action_state_payload(
        action_id="sim-000002",
        action="take_snapshot",
        target="front_camera",
        phase="completed",
        message="Captura registrada.",
    )

    assert payload["can_accept_normal_command"] is True
    assert "take_snapshot" in payload["suggested_next_actions"]


def test_action_state_payload_preserves_runtime_context() -> None:
    payload = action_state_payload(
        action_id="none",
        action="none",
        target="system",
        phase="idle",
        message="Runtime listo.",
        extra={"scenario": "lab_semantic"},
    )

    assert payload["extra"]["scenario"] == "lab_semantic"


def test_runtime_store_normalizes_and_replays_events() -> None:
    store = RuntimeActionStateStore()
    event = store.update(
        {
            "action_id": "sim-000003",
            "action": "return_home",
            "target": "safe_zone",
            "phase": "emergency_stopped",
            "message": "STOP aplicado.",
        }
    )

    snapshot = store.snapshot()
    assert event["id"] == 1
    assert snapshot["phase"] == "emergency_stopped"
    assert snapshot["can_accept_normal_command"] is False
    assert store.events_after(0)[0]["state"]["action"] == "return_home"
    assert store.events_after(event["id"]) == []


def test_runtime_state_normalizer_keeps_priority_commands_on_bad_payload() -> None:
    state = normalize_runtime_state({"phase": "unknown", "message": "raw"})

    assert state["phase"] == "unknown"
    assert state["can_accept_normal_command"] is True
    assert "emergency_abort_to_safe_zone" in state["allowed_priority_commands"]


def test_runtime_monitor_updates_from_action_state_topic_payload() -> None:
    store = RuntimeActionStateStore()
    monitor = RuntimeActionStateMonitor(store)

    monitor._handle_action_msg(
        _StringMsg(
            '{"action_id":"sim-000004","action":"go_to_charging_station",'
            '"target":"base","phase":"navigating","message":"Nav2 en marcha."}'
        )
    )

    snapshot = store.snapshot()
    assert snapshot["phase"] == "navigating"
    assert snapshot["action"] == "go_to_charging_station"
    assert snapshot["source"] == "ros_topic"


def test_runtime_monitor_falls_back_to_sim_status_action_state() -> None:
    store = RuntimeActionStateStore()
    monitor = RuntimeActionStateMonitor(store)

    monitor._handle_status_msg(
        _StringMsg(
            '{"ok":true,"action_state":{"action_id":"sim-000005",'
            '"action":"inspect_marker","target":"marker_23","phase":"completed",'
            '"message":"Inspeccion terminada."}}'
        )
    )

    snapshot = store.snapshot()
    assert snapshot["phase"] == "completed"
    assert snapshot["action"] == "inspect_marker"
    assert snapshot["target"] == "marker_23"
    assert snapshot["source"] == "sim_status.action_state"


def test_execution_result_payload_can_rebuild_hri_command() -> None:
    payload = command_payload_from_execution_result(
        '{"action":"go_to_charging_station","target":"base",'
        '"parameters":{"x_m":1.0,"y_m":-1.0}}'
    )

    assert payload["action"] == "go_to_charging_station"
    assert payload["target"] == "base"
    assert '"x_m": 1.0' in payload["parameters_json"]


def test_store_ignores_stale_updates_from_lagging_sources() -> None:
    store = RuntimeActionStateStore()

    fresh = store.update(
        {
            "phase": "completed",
            "action": "move_forward",
            "updated_at": "2026-06-12T10:00:05+00:00",
            "source": "ros_topic",
        }
    )
    stale = store.update(
        {
            "phase": "dispatching",
            "action": "move_forward",
            "updated_at": "2026-06-12T10:00:01+00:00",
            "source": "sim_status.action_state",
        }
    )

    assert fresh is not None
    assert stale is None
    snapshot = store.snapshot()
    assert snapshot["phase"] == "completed"
    assert snapshot["can_accept_normal_command"] is True


def test_soft_stop_releases_runtime_for_normal_commands() -> None:
    payload = action_state_payload(
        action_id="sim-000002",
        action="stop",
        target="system",
        phase="canceled",
        message="Parada publicada en /cmd_vel.",
    )
    state = normalize_runtime_state(payload)

    assert state["phase"] == "canceled"
    assert state["can_accept_normal_command"] is True


def test_action_state_payload_carries_command_id() -> None:
    payload = action_state_payload(
        action_id="sim-000003",
        command_id="run-20260612-abc",
        action="go_to_pose",
        target="base",
        phase="navigating",
        message="Nav2 navegando.",
    )
    assert payload["command_id"] == "run-20260612-abc"
