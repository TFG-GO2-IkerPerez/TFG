import pytest

from mock_hw.action_state import action_state_payload
from mock_hw.turtlebot_sim_adapter import command_payload_from_execution_result
from voice_gateway.runtime_events import (
    ACTION_STATE_TOPIC,
    INTERACTION_PHASES,
    INTERACTION_PHASE_ORDER,
    SIM_STATUS_TOPIC,
    TERMINAL_PHASES,
    RuntimeActionStateMonitor,
    RuntimeActionStateStore,
    normalize_runtime_state,
)


class _StringMsg:
    def __init__(self, data: str) -> None:
        self.data = data


class _SubscriptionNode:
    def __init__(self) -> None:
        self.topics: list[str] = []

    def create_subscription(self, _message_type, topic, _callback, _qos) -> None:
        self.topics.append(topic)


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


def test_action_state_payload_keeps_raw_diagnostics_out_of_public_speech() -> None:
    technical = "Marcador M7 sin goal de navegacion (conocidos: M1, M2)."
    payload = action_state_payload(
        action_id="sim-public-safe",
        action="inspect_marker",
        target="marker_7",
        phase="blocked",
        message=technical,
    )

    assert payload["message"] == technical
    assert payload["public_message"].startswith("No puedo completar esa tarea")
    assert "M7" not in payload["public_message"]
    assert "goal" not in payload["public_message"].lower()


def test_action_state_payload_prefers_explicit_public_message() -> None:
    payload = action_state_payload(
        action_id="sim-public-explicit",
        action="press_button",
        target="button_red",
        phase="completed",
        message="action_id=sim-public-explicit status=SUCCEEDED",
        public_message="He pulsado el boton rojo.",
    )

    assert payload["message"].startswith("action_id=")
    assert payload["public_message"] == "He pulsado el boton rojo."


def test_action_state_payload_emits_microsecond_timestamps() -> None:
    payload = action_state_payload(
        action_id="sim-precise",
        action="go_to_pose",
        target="base",
        phase="dispatching",
        message="Despacho iniciado.",
    )

    fractional = payload["updated_at"].split(".", 1)[1].split("+", 1)[0]
    assert len(fractional) == 6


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


def test_runtime_store_attaches_contextual_speech_without_changing_runtime_truth() -> (
    None
):
    observed: list[dict[str, object]] = []
    store = RuntimeActionStateStore(
        on_event=observed.append,
        public_response_builder=lambda state: (
            f"Respuesta publica para {state['action']} en {state['phase']}."
        ),
    )

    event = store.update(
        {
            "action_id": "sim-spoken-1",
            "command_id": "command-spoken-1",
            "action": "push_object",
            "phase": "completed",
            "message": "raw status=SUCCEEDED",
        }
    )

    assert event is not None
    assert event["state"]["message"] == "raw status=SUCCEEDED"
    assert event["state"]["spoken_response"] == (
        "Respuesta publica para push_object en completed."
    )
    assert observed[0]["spoken_response"] == event["state"]["spoken_response"]


def test_runtime_store_keeps_ingesting_when_public_response_builder_fails() -> None:
    def broken_builder(_state: dict[str, object]) -> str:
        raise RuntimeError("formatting unavailable")

    store = RuntimeActionStateStore(public_response_builder=broken_builder)

    event = store.update(
        {
            "action_id": "sim-spoken-2",
            "action": "take_snapshot",
            "phase": "dispatching",
            "message": "Despacho real conservado.",
        }
    )

    assert event is not None
    assert event["state"]["message"] == "Despacho real conservado."
    assert "spoken_response" not in event["state"]


def test_runtime_state_normalizer_keeps_priority_commands_on_bad_payload() -> None:
    state = normalize_runtime_state({"phase": "unknown", "message": "raw"})

    assert state["phase"] == "unknown"
    assert state["can_accept_normal_command"] is False
    assert "emergency_abort_to_safe_zone" in state["allowed_priority_commands"]
    assert state["public_message"] == ""


def test_runtime_state_normalizer_never_trusts_busy_acceptance_claim() -> None:
    state = normalize_runtime_state(
        {
            "phase": "navigating",
            "can_accept_normal_command": True,
            "message": "Payload inconsistente.",
        }
    )

    assert state["can_accept_normal_command"] is False


@pytest.mark.parametrize("phase", sorted(INTERACTION_PHASES))
def test_runtime_state_normalizer_keeps_visible_interaction_phases_active(
    phase: str,
) -> None:
    state = normalize_runtime_state({"phase": phase, "can_accept_normal_command": True})

    assert state["phase"] == phase
    assert state["can_accept_normal_command"] is False
    assert phase not in TERMINAL_PHASES
    assert "stop" in state["allowed_priority_commands"]
    assert "emergency_stop" in state["allowed_priority_commands"]
    assert "report_status" in state["allowed_priority_commands"]


def test_runtime_store_replays_visible_interaction_until_completed() -> None:
    store = RuntimeActionStateStore()
    phases = [*INTERACTION_PHASE_ORDER, "completed"]

    for index, phase in enumerate(phases):
        event = store.update(
            {
                "action_id": "sim-interaction",
                "command_id": "command-interaction",
                "action": "pick_object",
                "phase": phase,
                "updated_at": f"2026-07-17T10:00:{index:02d}+00:00",
            }
        )
        assert event is not None
        assert store.snapshot()["phase"] == phase

    assert store.snapshot()["phase"] == "completed"
    assert [event["state"]["phase"] for event in store.events_after(0)] == phases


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
    monitor = RuntimeActionStateMonitor(store, target_mode="SIMULATION")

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


def test_hardware_monitor_does_not_subscribe_to_or_accept_sim_status() -> None:
    store = RuntimeActionStateStore()
    monitor = RuntimeActionStateMonitor(store, target_mode="HARDWARE_FULL_LAB")
    node = _SubscriptionNode()

    monitor._register_subscriptions(node, object, object())
    monitor._handle_status_msg(
        _StringMsg(
            '{"ok":true,"action_state":{"action_id":"sim-forbidden",'
            '"command_id":"command-forbidden","action":"go_to_pose",'
            '"phase":"completed"}}'
        )
    )

    assert monitor.accepts_sim_status is False
    assert node.topics == [ACTION_STATE_TOPIC]
    assert store.snapshot()["available"] is False
    assert store.events_after(0) == []


def test_monitor_uses_hardware_environment_without_app_wiring(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")

    monitor = RuntimeActionStateMonitor(RuntimeActionStateStore())
    node = _SubscriptionNode()
    monitor._register_subscriptions(node, object, object())

    assert monitor.target_mode == "HARDWARE_MICRO_LAB"
    assert monitor.accepts_sim_status is False
    assert node.topics == [ACTION_STATE_TOPIC]


def test_simulation_monitor_keeps_both_runtime_sources() -> None:
    monitor = RuntimeActionStateMonitor(
        RuntimeActionStateStore(), target_mode="SIMULATION"
    )
    node = _SubscriptionNode()

    monitor._register_subscriptions(node, object, object())

    assert monitor.accepts_sim_status is True
    assert node.topics == [ACTION_STATE_TOPIC, SIM_STATUS_TOPIC]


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
            "action_id": "action-fresh",
            "command_id": "command-fresh",
            "phase": "completed",
            "action": "move_forward",
            "updated_at": "2026-06-12T10:00:05+00:00",
            "source": "ros_topic",
        }
    )
    stale = store.update(
        {
            "action_id": "action-fresh",
            "command_id": "command-fresh",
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


@pytest.mark.parametrize("phase", sorted(TERMINAL_PHASES))
def test_terminal_state_without_ids_is_rejected_before_event_or_callback(
    phase: str,
) -> None:
    callbacks: list[dict[str, object]] = []
    store = RuntimeActionStateStore(on_event=callbacks.append)

    event = store.update(
        {
            "action_id": "none",
            "command_id": "none",
            "action": "go_to_pose",
            "phase": phase,
            "message": "Terminal sin correlacion.",
        }
    )

    assert event is None
    assert store.snapshot()["available"] is False
    assert store.events_after(0) == []
    assert callbacks == []


def test_terminal_state_with_command_id_is_accepted() -> None:
    store = RuntimeActionStateStore()

    event = store.update(
        {
            "command_id": "command-terminal",
            "action": "take_snapshot",
            "phase": "completed",
        }
    )

    assert event is not None
    assert store.snapshot()["command_id"] == "command-terminal"
    assert store.snapshot()["phase"] == "completed"


def test_newer_terminal_for_different_action_cannot_release_active_action() -> None:
    store = RuntimeActionStateStore()
    store.update(
        {
            "action_id": "action-active",
            "command_id": "command-active",
            "action": "go_to_pose",
            "phase": "navigating",
            "updated_at": "2026-07-14T10:00:00+00:00",
        }
    )

    unrelated = store.update(
        {
            "action_id": "action-other",
            "command_id": "command-other",
            "action": "go_to_pose",
            "phase": "completed",
            "updated_at": "2026-07-14T10:00:01+00:00",
        }
    )

    assert unrelated is None
    assert store.snapshot()["action_id"] == "action-active"
    assert store.snapshot()["phase"] == "navigating"


def test_same_timestamp_terminal_for_old_action_cannot_replace_active_action() -> None:
    store = RuntimeActionStateStore()
    timestamp = "2026-07-14T10:00:00+00:00"

    store.update(
        {
            "action_id": "action-a",
            "action": "go_to_pose",
            "phase": "navigating",
            "updated_at": timestamp,
        }
    )
    store.update(
        {
            "action_id": "action-b",
            "action": "return_home",
            "phase": "navigating",
            "updated_at": timestamp,
        }
    )
    stale_terminal = store.update(
        {
            "action_id": "action-a",
            "action": "go_to_pose",
            "phase": "completed",
            "updated_at": timestamp,
            "source": "sim_status.action_state",
        }
    )

    assert stale_terminal is None
    assert store.snapshot()["action_id"] == "action-b"
    assert store.snapshot()["phase"] == "navigating"


def test_uncorrelated_idle_cannot_release_identified_busy_action() -> None:
    store = RuntimeActionStateStore()
    store.update(
        {
            "action_id": "action-active",
            "command_id": "command-active",
            "action": "go_to_pose",
            "phase": "navigating",
            "updated_at": "2026-07-14T10:00:00+00:00",
        }
    )

    uncorrelated_idle = store.update(
        {
            "action_id": "none",
            "action": "none",
            "phase": "idle",
            "updated_at": "2026-07-14T10:00:01+00:00",
        }
    )

    assert uncorrelated_idle is None
    assert store.snapshot()["action_id"] == "action-active"
    assert store.snapshot()["phase"] == "navigating"


def test_matching_command_can_add_action_id_without_losing_terminal_event() -> None:
    store = RuntimeActionStateStore()
    store.update(
        {
            "action_id": "none",
            "command_id": "command-active",
            "action": "go_to_pose",
            "phase": "dispatching",
            "updated_at": "2026-07-14T10:00:00+00:00",
        }
    )

    completed = store.update(
        {
            "action_id": "action-active",
            "command_id": "command-active",
            "action": "go_to_pose",
            "phase": "completed",
            "updated_at": "2026-07-14T10:00:01+00:00",
        }
    )

    assert completed is not None
    assert store.snapshot()["action_id"] == "action-active"
    assert store.snapshot()["phase"] == "completed"


def test_preempting_state_cannot_regress_to_navigation_for_same_action() -> None:
    store = RuntimeActionStateStore()
    store.update(
        {
            "action_id": "action-active",
            "command_id": "command-active",
            "action": "go_to_pose",
            "phase": "preempting",
            "updated_at": "2026-07-14T10:00:00+00:00",
        }
    )

    regression = store.update(
        {
            "action_id": "action-active",
            "command_id": "command-active",
            "action": "go_to_pose",
            "phase": "navigating",
            "updated_at": "2026-07-14T10:00:01+00:00",
        }
    )

    assert regression is None
    assert store.snapshot()["phase"] == "preempting"


def test_duplicate_sources_cannot_regress_same_action_at_tied_timestamp() -> None:
    store = RuntimeActionStateStore()
    timestamp = "2026-07-14T10:00:00+00:00"
    completed = store.update(
        {
            "action_id": "action-a",
            "action": "go_to_pose",
            "phase": "completed",
            "updated_at": timestamp,
            "source": "ros_topic",
        }
    )
    duplicate_regression = store.update(
        {
            "action_id": "action-a",
            "action": "go_to_pose",
            "phase": "dispatching",
            "updated_at": timestamp,
            "source": "sim_status.action_state",
        }
    )

    assert completed is not None
    assert duplicate_regression is None
    assert store.snapshot()["phase"] == "completed"
    assert len(store.events_after(0)) == 1


def test_duplicate_source_copy_does_not_emit_a_second_event() -> None:
    store = RuntimeActionStateStore()
    timestamp = "2026-07-14T10:00:00.123456+00:00"
    state = {
        "action_id": "action-duplicate",
        "action": "return_home",
        "phase": "navigating",
        "updated_at": timestamp,
        "message": "Nav2 navegando.",
    }

    direct = store.update({**state, "source": "ros_topic"})
    duplicate = store.update({**state, "source": "sim_status.action_state"})

    assert direct is not None
    assert duplicate is None
    assert len(store.events_after(0)) == 1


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
