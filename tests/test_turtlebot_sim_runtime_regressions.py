from __future__ import annotations

import json
import math
from types import SimpleNamespace

import pytest

from mock_hw import turtlebot_sim_adapter as sim_adapter
from mock_hw.simulation_interaction import (
    INTERACTION_REACH_TOLERANCE_M,
    interaction_duration_s,
    interaction_reach_m,
)


def test_cancel_navigation_clears_stale_work_and_stops_before_release() -> None:
    events: list[str] = []

    class Goal:
        def cancel_goal_async(self) -> None:
            events.append("cancel_goal")

    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.nav_generation = 4
    subject.deferred_nav_goal = {"stale": True}
    subject.nav_goal_deadline = 9.0
    subject.active_nav_goal = Goal()
    subject.nav_request_pending = False
    subject.nav_cancel_pending = False
    subject.nav_cancel_deadline = 0.0
    subject.nav_cancel_timeout_s = 2.0
    subject.nav_queue = [{"stale": True}]
    subject.pending_task = {"stale": True}
    subject.interaction_approach = {"stale": True}
    subject.nav_dwell_until = 5.0
    subject.nav_dwell_time_s = 1.0
    subject.nav_route_name = "stale_route"
    subject.pending_orbital_refresh_deadline = 8.0
    subject.pending_discovery_scan = True
    subject.snapshot_target_key = "stale_target"
    subject._publish_zero_twist = lambda: events.append("zero_twist")
    subject._set_action_state = lambda *_args, **_kwargs: events.append("canceled")
    subject._clear_recovery = lambda: events.append("clear_recovery")
    subject._cancel_interaction_animation = lambda: events.append("clear_interaction")
    subject._clear_guided_route = lambda: events.append("clear_guided")

    subject._cancel_navigation(clear_workflow=True)

    assert events[:3] == ["zero_twist", "cancel_goal", "canceled"]
    assert subject.nav_cancel_pending is True
    assert subject.deferred_nav_goal is None
    assert subject.nav_queue == []
    assert subject.pending_task is None
    assert subject.interaction_approach is None
    assert subject.nav_route_name is None
    assert subject.pending_orbital_refresh_deadline == 0.0
    assert subject.pending_discovery_scan is False
    assert subject.snapshot_target_key is None


def test_cancel_exception_cannot_prevent_zero_twist_or_workflow_cleanup() -> None:
    events: list[str] = []

    class BrokenGoal:
        @staticmethod
        def cancel_goal_async() -> None:
            raise RuntimeError("DDS cancel failed")

    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.nav_generation = 1
    subject.deferred_nav_goal = None
    subject.nav_goal_deadline = 4.0
    subject.active_nav_goal = BrokenGoal()
    subject.nav_request_pending = False
    subject.nav_cancel_pending = False
    subject.nav_cancel_deadline = 0.0
    subject.nav_cancel_timeout_s = 1.0
    subject.nav_queue = [{"stale": True}]
    subject.pending_task = {"stale": True}
    subject.interaction_approach = None
    subject.interaction_animation = None
    subject.nav_dwell_until = 2.0
    subject.nav_dwell_time_s = 1.0
    subject.nav_route_name = "inspection"
    subject.pending_orbital_refresh_deadline = 3.0
    subject.pending_discovery_scan = True
    subject.snapshot_target_key = "ball_orange"
    subject.recovery_active = False
    subject.recovery_fallbacks = []
    subject.recovery_action = None
    subject._publish_zero_twist = lambda: events.append("zero_twist")
    subject._set_action_state = lambda *_args, **_kwargs: events.append("canceled")
    subject._clear_recovery = lambda: events.append("clear_recovery")
    subject._cancel_interaction_animation = lambda: events.append("clear_interaction")
    subject._clear_guided_route = lambda: events.append("clear_guided")
    subject.get_logger = lambda: SimpleNamespace(
        warn=lambda _message: events.append("warn")
    )

    subject._cancel_navigation(clear_workflow=True)

    assert events[:3] == ["zero_twist", "warn", "canceled"]
    assert subject.active_nav_goal is None
    assert subject.nav_cancel_pending is True
    assert subject.nav_queue == []
    assert subject.pending_task is None


def test_stop_cleans_runtime_and_next_order_gets_a_fresh_identity() -> None:
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.nav_generation = 2
    subject.deferred_nav_goal = {"stale": True}
    subject.nav_goal_deadline = 8.0
    subject.active_nav_goal = None
    subject.nav_request_pending = False
    subject.nav_request_generation = 0
    subject.nav_cancel_pending = False
    subject.nav_cancel_deadline = 0.0
    subject.nav_cancel_timeout_s = 2.0
    subject.nav_queue = [{"stale": True}]
    subject.pending_task = {"stale": True}
    subject.interaction_approach = {"stale": True}
    subject.interaction_animation = {
        "action": "push_object",
        "object_key": "ball_orange",
    }
    subject.object_runtime = {
        "ball_orange": {
            "held": False,
            "interaction_state": "interaction_in_progress",
        }
    }
    subject.arm_state = {"pose": "push", "gripper": "open", "held_object": None}
    subject.button_depression_m = 0.0
    subject.nav_dwell_until = 5.0
    subject.nav_dwell_time_s = 1.0
    subject.nav_route_name = "inspection"
    subject.pending_orbital_refresh_deadline = 4.0
    subject.pending_discovery_scan = True
    subject.snapshot_target_key = "ball_orange"
    subject.recovery_active = True
    subject.recovery_fallbacks = [{"x_m": -2.0, "y_m": 0.0}]
    subject.recovery_action = "return_home"
    subject.guided_route_active = True
    subject.guided_route_id = "guided_objects"
    subject.guided_route_total = 1
    subject.guided_route_index = 0
    subject.guided_current_waypoint = {"target_name": "ball_orange"}
    subject.guided_transit_active = False
    subject.motion_twist = object()
    subject.motion_kind = "translation"
    subject.status = {}
    subject._publish_zero_twist = lambda: None
    subject._sync_gazebo_object = lambda _key: None
    subject._sync_gazebo_button_plunger = lambda _key: None
    subject._set_action_state = lambda *_args, **_kwargs: None

    subject._stop()

    assert subject.nav_queue == []
    assert subject.pending_task is None
    assert subject.interaction_approach is None
    assert subject.interaction_animation is None
    assert subject.recovery_active is False
    assert subject.recovery_action is None
    assert subject.nav_route_name is None
    assert subject.motion_twist is None
    assert subject.motion_kind is None

    subject.action_sequence = 9
    subject.active_action_id = "sim-000009"
    subject.active_command_id = "stop-1"
    subject.active_action_started_at = "old"
    subject.active_action = "stop"
    subject.active_target = "base"
    subject.current_action_state = {"phase": "canceled", "action": "stop"}
    next_command = SimpleNamespace(
        action="move_forward",
        target="base",
        command_id="move-1",
    )

    preempting = subject._prepare_action_identity(next_command)

    assert preempting is False
    assert subject.action_sequence == 10
    assert subject.active_command_id == "move-1"
    assert subject.active_action == "move_forward"


def test_emergency_abort_stops_before_requesting_safe_navigation() -> None:
    events: list[object] = []
    subject = SimpleNamespace(
        status={},
        _stop=lambda: events.append("stop"),
        _set_action_state=lambda phase, _message: events.append(phase),
        _begin_recovery_nav=lambda goals, *, action: events.append(
            ("recover", action, list(goals))
        ),
    )

    sim_adapter.TurtleBotHriAdapter._emergency_abort_to_safe_zone(subject)

    assert events[0] == "stop"
    assert events[1] == "preempting"
    assert events[2][0:2] == ("recover", "emergency_abort_to_safe_zone")


def test_hazard_route_contains_only_active_scenario_stations() -> None:
    visible = {
        "safe_zone": {"x_m": -2.0, "y_m": -0.5},
        "inspection_station": {"x_m": 1.0, "y_m": 2.0},
    }
    subject = SimpleNamespace(
        visible_stations=visible,
        routes={
            "hazardous": [
                {"x_m": 1.0, "y_m": 2.0, "label": "inspection"},
                {"x_m": 1.85, "y_m": -1.35, "label": "hidden hazard"},
                {"x_m": -2.0, "y_m": -0.5, "label": "safe"},
            ]
        },
    )

    route = sim_adapter.TurtleBotHriAdapter._active_scenario_route(subject, "hazardous")

    assert [goal["label"] for goal in route] == ["inspection", "safe"]


def test_standard_patrol_dispatches_only_active_scenario_stations() -> None:
    dispatched: list[list[dict[str, object]]] = []
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.interaction_animation = None
    subject.interaction_generation = 0
    subject.gazebo_update_sequence = 0
    subject.interaction_approach = None
    subject.current_action_state = {"phase": "idle", "action": "none"}
    subject.active_action = "patrol_route"
    subject.guided_route_active = False
    subject.status = {}
    subject.routes = {
        "inspection": [
            {"x_m": 1.0, "y_m": 2.0, "label": "visible"},
            {"x_m": 2.5, "y_m": -1.5, "label": "other scenario"},
        ]
    }
    subject.visible_stations = {"inspection_station": {"x_m": 1.0, "y_m": 2.0}}
    subject.nav_queue = []
    subject.pending_task = None
    subject.nav_route_name = None
    subject.nav_dwell_time_s = 0.0
    subject._prepare_action_identity = lambda _command: False
    subject._cancel_navigation = lambda clear_workflow: None
    subject._set_action_state = lambda *_args, **_kwargs: None
    subject._send_next_goal = lambda: dispatched.append(list(subject.nav_queue))
    subject._publish_dynamic_outputs = lambda: None
    subject._publish_status = lambda: None
    command = SimpleNamespace(
        action="patrol_route",
        target="base",
        command_id="patrol-1",
        parameters_json='{"route_name":"inspection"}',
    )

    subject._execute(command)

    assert dispatched == [[{"x_m": 1.0, "y_m": 2.0, "label": "visible"}]]
    assert subject.nav_route_name == "inspection"


def test_markers_and_locations_are_limited_to_active_scenario() -> None:
    subject = SimpleNamespace(
        visible_stations={
            "safe_zone": {"x_m": -2.0, "y_m": -0.5},
            "inspection_station": {
                "x_m": 1.0,
                "y_m": 2.0,
                "marker_id": "23",
            },
        },
        marker_goals={
            "23": {"x_m": 1.0, "y_m": 1.55, "marker_id": "23"},
            "1": {"x_m": -0.4, "y_m": 0.85, "marker_id": "1"},
        },
    )

    visible_goal, visible_id = sim_adapter.TurtleBotHriAdapter._resolve_marker_goal(
        subject, {"marker_id": "23"}
    )
    absent_goal, absent_id = sim_adapter.TurtleBotHriAdapter._resolve_marker_goal(
        subject, {"marker_id": "1"}
    )

    assert visible_id == "23" and visible_goal is not None
    assert absent_id == "1" and absent_goal is None
    assert sim_adapter.TurtleBotHriAdapter._scenario_station_goal(
        subject, "safe_zone"
    ) == {"x_m": -2.0, "y_m": -0.5}
    assert (
        sim_adapter.TurtleBotHriAdapter._scenario_station_goal(
            subject, "charging_station"
        )
        is None
    )


def test_guided_route_is_available_in_office_scenario() -> None:
    events: list[object] = []
    subject = SimpleNamespace(
        routes={"guided_objects": [{"x_m": 1.0, "y_m": 0.0}]},
        scenario_name="lab_office",
        status={},
        guided_route_active=False,
        guided_route_id=None,
        guided_route_total=0,
        guided_route_index=-1,
        guided_current_waypoint=None,
        nav_route_name=None,
        nav_queue=[],
        _active_guided_route=lambda _name: [{"x_m": 1.0, "y_m": 0.0}],
        _cancel_navigation=lambda clear_workflow: events.append(
            ("cancel", clear_workflow)
        ),
        _send_next_guided_goal=lambda: events.append("next"),
        _set_action_state=lambda *_args, **_kwargs: events.append("terminal"),
    )

    sim_adapter.TurtleBotHriAdapter._start_guided_route(subject, "guided_objects")

    assert subject.guided_route_active is True
    assert subject.guided_route_total == 1
    assert subject.nav_queue == [{"x_m": 1.0, "y_m": 0.0}]
    assert events == [("cancel", True), "next"]


def test_guided_route_filters_hidden_object_stops_before_nav_dispatch() -> None:
    subject = SimpleNamespace(
        routes={
            "guided_objects": [
                {"target_name": "ball_orange", "x_m": 1.0, "y_m": 0.0},
                {"target_name": "bottle_green", "x_m": 2.0, "y_m": 0.0},
            ]
        },
        visible_interactable_objects={"ball_orange": {"object_class": "ball"}},
        visible_stations={},
    )

    route = sim_adapter.TurtleBotHriAdapter._active_guided_route(
        subject, "guided_objects"
    )

    assert route == [{"target_name": "ball_orange", "x_m": 1.0, "y_m": 0.0}]


def test_exploration_tour_is_finite_and_uses_reachable_visible_entities() -> None:
    subject = SimpleNamespace(
        visible_interactable_objects={
            "ball_orange": {"object_class": "ball", "color_name": "orange"},
            "bottle_green": {"object_class": "bottle", "color_name": "green"},
        },
        object_runtime={
            "ball_orange": {"held": False},
            "bottle_green": {"held": True},
        },
        _active_scenario_route=lambda _name: [
            {"x_m": 0.2, "y_m": 0.3, "label": "checkpoint"}
        ],
        _goal_inside_geofence=lambda goal: float(goal["x_m"]) < 2.0,
        _object_navigation_goals=lambda parameters: (
            str(parameters["target_name"]),
            [
                {
                    "x_m": 1.1,
                    "y_m": 0.7,
                    "label": str(parameters["target_name"]),
                }
            ],
        ),
    )

    goals = sim_adapter.TurtleBotHriAdapter._exploration_tour_goals(subject)

    assert len(goals) == 2
    assert goals[0]["label"] == "checkpoint"
    assert goals[1]["exploration_target"] == "ball_orange"
    assert all(goal.get("exploration_target") != "bottle_green" for goal in goals)


def test_exploration_arrival_and_completion_use_natural_confirmed_summary() -> None:
    subject = SimpleNamespace(
        nav_route_name="exploration",
        status={
            "last_goal": {
                "x_m": 1.0,
                "y_m": 0.5,
                "exploration_target": "ball_orange",
            },
            "exploration_visited_targets": [],
        },
        vision_state={},
        object_runtime={
            "ball_orange": {"held": False},
            "bottle_green": {"held": False},
        },
    )

    arrival = sim_adapter.TurtleBotHriAdapter._record_exploration_arrival(subject)
    completion = sim_adapter.TurtleBotHriAdapter._exploration_completion_message(
        subject
    )

    assert "la pelota naranja" in str(arrival)
    assert "He llegado hasta la pelota naranja." in str(arrival)
    assert "junto a el" not in str(arrival)
    assert subject.status["exploration_visited_targets"] == ["ball_orange"]
    assert "visitar 1 punto" in completion
    assert "2 objetos" in completion
    assert "la pelota naranja" in completion
    assert "la botella verde" in completion


def test_exploration_station_arrival_uses_public_environment_name() -> None:
    subject = SimpleNamespace(
        nav_route_name="exploration",
        status={
            "last_goal": {
                "x_m": -1.05,
                "y_m": 2.15,
                "label": "Punto 32 - Checkpoint conocido",
                "short_label": "P32\nCHECK",
                "zone_type": "known_checkpoint",
            },
            "exploration_visited_targets": [],
        },
        vision_state={},
    )

    arrival = sim_adapter.TurtleBotHriAdapter._record_exploration_arrival(subject)

    assert arrival == ("He llegado hasta el punto 32. Continuo con la exploracion.")
    assert "check" not in arrival.lower()


def test_exploration_skips_unreachable_goal_and_continues() -> None:
    continued: list[str] = []
    subject = SimpleNamespace(
        nav_route_name="exploration",
        status={"last_goal": {"label": "blocked target"}},
        _set_action_state=lambda phase, _message: continued.append(phase),
        _send_next_goal=lambda: continued.append("next"),
    )

    handled = sim_adapter.TurtleBotHriAdapter._continue_exploration_after_failure(
        subject, 6
    )

    assert handled is True
    assert continued == ["navigating", "next"]
    assert subject.status["exploration_skipped_goals"] == [
        {"goal": {"label": "blocked target"}, "reason": "6"}
    ]


def test_guided_continue_waits_for_contact_then_advances_without_deadlock() -> None:
    states: list[str] = []
    advances: list[str] = []
    subject = SimpleNamespace(
        guided_route_active=True,
        interaction_approach=None,
        interaction_animation={"action": "press_button"},
        guided_continue_pending=False,
        active_nav_goal=None,
        nav_request_pending=False,
        nav_queue=[{"x_m": 1.0, "y_m": 0.0}],
        status={},
        _set_action_state=lambda phase, _message, **_extra: states.append(phase),
        _publish_status=lambda: None,
        _send_next_guided_goal=lambda: advances.append("next"),
    )

    sim_adapter.TurtleBotHriAdapter._continue_guided_route(subject)
    assert states == ["interacting"]
    assert subject.guided_continue_pending is True
    assert advances == []

    subject.interaction_animation = None
    subject.interaction_generation = 0
    subject.gazebo_update_sequence = 0
    sim_adapter.TurtleBotHriAdapter._continue_guided_route(subject)
    assert advances == ["next"]
    assert subject.guided_continue_pending is False


def test_runtime_status_message_only_narrates_confirmed_fields() -> None:
    subject = SimpleNamespace(
        status={"mode": "nav2", "robot_pose": {"x_m": 1.2, "y_m": -0.4}},
        object_runtime={
            "green_bottle": {"held": False},
            "ball_orange": {"held": False},
        },
        guided_route_active=False,
        guided_route_id=None,
        guided_route_index=-1,
        guided_route_total=0,
        nav_route_name="exploration",
    )

    message = sim_adapter.TurtleBotHriAdapter._runtime_status_message(
        subject,
        previous_action="explore_environment",
        previous_phase="navigating",
    )

    assert "Estoy navegando hacia el destino actual" in message
    assert "Tengo localizados la botella verde y la pelota naranja" in message
    assert "Sigo con la exploracion" in message
    assert "x=1.2" not in message
    assert "estado" not in message.lower()
    assert "runtime" not in message.lower()


def test_target_snapshot_records_front_approach_metadata(monkeypatch) -> None:
    monkeypatch.setattr(
        sim_adapter,
        "String",
        lambda **values: SimpleNamespace(**values),
        raising=False,
    )
    published: list[object] = []
    terminal_phases: list[str] = []
    subject = SimpleNamespace(
        last_snapshot_camera=None,
        snapshot_target_key=None,
        vision_state={"front_snapshots": 0, "external_snapshots": 0},
        status={},
        snapshot_event_pub=SimpleNamespace(publish=published.append),
        _save_snapshot=lambda _camera: {"camera": "front", "path": "/tmp/front.ppm"},
        _set_action_state=lambda phase, *_args, **_kwargs: terminal_phases.append(
            phase
        ),
        _complete_action=lambda _action: pytest.fail(
            "Targeted photos use a contextual completion."
        ),
    )

    captured = sim_adapter.TurtleBotHriAdapter._capture_snapshot(
        subject, "front", target_key="bottle_green"
    )

    assert captured is True
    assert subject.snapshot_target_key == "bottle_green"
    assert subject.vision_state["front_snapshots"] == 1
    assert subject.status["last_snapshot"]["target_name"] == "bottle_green"
    assert subject.status["last_snapshot"]["capture_pose"] == "front_approach"
    assert terminal_phases == ["completed"]
    assert len(published) == 1


def test_target_snapshot_completion_describes_front_approach(monkeypatch) -> None:
    monkeypatch.setattr(
        sim_adapter,
        "String",
        lambda **values: SimpleNamespace(**values),
        raising=False,
    )
    terminal: list[tuple[str, str, dict[str, object]]] = []
    subject = SimpleNamespace(
        last_snapshot_camera=None,
        snapshot_target_key=None,
        vision_state={"front_snapshots": 0, "external_snapshots": 0},
        status={},
        snapshot_event_pub=SimpleNamespace(publish=lambda _event: None),
        _save_snapshot=lambda _camera: {"camera": "front", "path": "/tmp/front.ppm"},
        _set_action_state=lambda phase, message, **extra: terminal.append(
            (phase, message, extra)
        ),
        _complete_action=lambda _action: pytest.fail(
            "A targeted photo must use its truthful contextual completion."
        ),
    )

    captured = sim_adapter.TurtleBotHriAdapter._capture_snapshot(
        subject, "front", target_key="bottle_green"
    )

    assert captured is True
    assert terminal[0][0] == "completed"
    assert "foto frontal de la botella verde" in terminal[0][1]
    assert "sin moverme" not in terminal[0][1]


def test_object_inspection_navigates_before_reporting_completion() -> None:
    events: list[object] = []
    subject = SimpleNamespace(
        status={},
        vision_state={},
        pending_task=None,
        _object_navigation_goals=lambda _parameters: (
            "box_blue",
            [{"x_m": 1.4, "y_m": 0.2, "yaw_deg": 180.0}],
        ),
        _cancel_navigation=lambda clear_workflow: events.append(
            ("cancel", clear_workflow)
        ),
        _send_nav_goal=lambda goal: events.append(("navigate", goal)),
        _set_action_state=lambda *_args, **_kwargs: events.append("terminal"),
        _publish_status=lambda: None,
        _complete_action=lambda *_args, **_kwargs: events.append("completed"),
    )

    sim_adapter.TurtleBotHriAdapter._start_object_inspection(
        subject, {"target_name": "caja azul"}
    )

    assert subject.pending_task == {
        "action": "inspect",
        "target_name": "box_blue",
    }
    assert subject.vision_state["mode"] == "approaching_for_inspection:box_blue"
    assert events == [
        ("cancel", True),
        ("navigate", {"x_m": 1.4, "y_m": 0.2, "yaw_deg": 180.0}),
    ]


@pytest.mark.parametrize(
    ("object_key", "base_pose", "runtime_pose", "expected_offset"),
    [
        (
            "bottle_green",
            {"x_m": -2.35, "y_m": 1.2, "yaw_deg": 0.0},
            {"x_m": -1.4, "y_m": 0.8, "z_offset_m": 0.42, "yaw_deg": 135.0},
            (0.95, -0.4, 0.42),
        ),
        (
            "ball_orange",
            {"x_m": -2.05, "y_m": 2.65, "yaw_deg": 0.0},
            {"x_m": -1.8, "y_m": 2.15, "z_offset_m": 0.0, "yaw_deg": 90.0},
            (0.25, -0.5, 0.0),
        ),
    ],
)
def test_gazebo_object_update_uses_sdf_base_relative_offset(
    monkeypatch,
    object_key: str,
    base_pose: dict[str, float],
    runtime_pose: dict[str, float],
    expected_offset: tuple[float, float, float],
) -> None:
    class FakePose:
        def __init__(self) -> None:
            self.position = SimpleNamespace(x=0.0, y=0.0, z=0.0)
            self.orientation = SimpleNamespace(x=0.0, y=0.0, z=0.0, w=0.0)

    class FakeSetEntityState:
        class Request:
            def __init__(self) -> None:
                self.state = SimpleNamespace(
                    name="", reference_frame="", pose=FakePose()
                )

    class PendingCall:
        def add_done_callback(self, callback) -> None:  # noqa: ANN001
            self.callback = callback

    class GazeboClient:
        def __init__(self) -> None:
            self.requests: list[object] = []

        @staticmethod
        def service_is_ready() -> bool:
            return True

        def call_async(self, request):  # noqa: ANN001, ANN201
            self.requests.append(request)
            return PendingCall()

    monkeypatch.setattr(
        sim_adapter, "SetEntityState", FakeSetEntityState, raising=False
    )
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.gazebo_state_client = GazeboClient()
    subject.gazebo_entity_updates = {}
    subject.object_runtime = {object_key: runtime_pose}
    subject.visible_interactable_objects = {object_key: base_pose}
    subject.interaction_animation = None
    subject._record_gazebo_update = lambda *_args, **_kwargs: None

    sim_adapter.TurtleBotHriAdapter._sync_gazebo_object(subject, object_key)

    state = subject.gazebo_state_client.requests[0].state
    assert state.reference_frame == "world"
    assert (state.pose.position.x, state.pose.position.y, state.pose.position.z) == (
        pytest.approx(expected_offset[0]),
        pytest.approx(expected_offset[1]),
        pytest.approx(expected_offset[2]),
    )
    # The generated SDF carries each object's authored orientation. Applying a
    # second absolute yaw through SetEntityState rotates the object twice.
    assert state.pose.orientation.x == pytest.approx(0.0)
    assert state.pose.orientation.y == pytest.approx(0.0)
    assert state.pose.orientation.z == pytest.approx(0.0)
    assert state.pose.orientation.w == pytest.approx(1.0)


def test_gazebo_effect_context_uses_model_coordinates_for_object_readback() -> None:
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.gazebo_update_sequence = 0
    subject.visible_interactable_objects = {
        "bottle_green": {"x_m": -2.35, "y_m": 1.2, "yaw_deg": 0.0}
    }
    subject.object_runtime = {
        "bottle_green": {"x_m": -1.4, "y_m": 0.8, "z_offset_m": 0.42}
    }
    subject.interaction_animation = {
        "generation": 7,
        "requires_gazebo_effect": True,
        "gazebo_effect_target": "bottle_green",
        "start_x_m": -1.4,
        "start_y_m": 0.8,
        "start_z_m": 0.42,
    }

    context = subject._gazebo_effect_request_context("bottle_green", (0.95, -0.4, 0.42))

    assert context is not None
    assert context["expected_pose"] == pytest.approx((0.95, -0.4, 0.42))
    assert context["origin_pose"] == pytest.approx((0.95, -0.4, 0.42))
    assert context["generation"] == 7


def test_discovery_inventory_is_relative_to_current_robot_pose_and_yaw(
    monkeypatch,
) -> None:
    class FakeString:
        def __init__(self) -> None:
            self.data = ""

    class Publisher:
        def __init__(self) -> None:
            self.messages: list[FakeString] = []

        def publish(self, message: FakeString) -> None:
            self.messages.append(message)

    captured: dict[str, object] = {}

    def inventory_for_current_pose(
        _scenario: str, **kwargs: object
    ) -> dict[str, object]:
        captured.update(kwargs)
        scan_x = float(kwargs.get("robot_x_m", 0.0))
        scan_y = float(kwargs.get("robot_y_m", 0.0))
        scan_yaw = float(kwargs.get("robot_yaw_deg", 0.0))
        return {
            "scan_origin": {"x_m": scan_x, "y_m": scan_y, "yaw_deg": scan_yaw},
            "detections": [
                {
                    "object_id": "ball_orange",
                    "object_class": "ball",
                    "color": "orange",
                    "x_m": 1.0,
                    "y_m": 3.0,
                }
            ],
        }

    monkeypatch.setattr(sim_adapter, "String", FakeString, raising=False)
    monkeypatch.setattr(
        sim_adapter, "discovery_inventory_for_scenario", inventory_for_current_pose
    )
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.scenario_name = "lab_semantic"
    subject.current_pose = (2.0, 3.0)
    subject.current_yaw = math.pi / 2.0
    subject.object_runtime = {
        "ball_orange": {
            "x_m": 1.0,
            "y_m": 3.0,
            "interaction_state": "available",
            "held": False,
        }
    }
    subject.discovery_pub = Publisher()
    subject.status = {}
    subject.discovery_scan_complete = False
    subject._next_discovery_inventory_revision = lambda: "revision-1"

    inventory = subject._publish_discovery_inventory()

    assert captured["robot_x_m"] == pytest.approx(2.0)
    assert captured["robot_y_m"] == pytest.approx(3.0)
    assert captured["robot_yaw_deg"] == pytest.approx(90.0)
    assert captured["max_range_m"] >= 20.0
    assert inventory["scan_origin"] == {"x_m": 2.0, "y_m": 3.0, "yaw_deg": 90.0}
    detection = inventory["detections"][0]
    assert detection["distance_m"] == pytest.approx(1.0)
    assert detection["bearing_deg"] == pytest.approx(90.0)
    published = json.loads(subject.discovery_pub.messages[0].data)
    assert published["detections"][0]["bearing_deg"] == pytest.approx(90.0)


def _interaction_runtime(object_class: str = "button"):
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.visible_interactable_objects = {
        "target": {
            "object_class": object_class,
            "label": "Target",
            "x_m": 1.0,
            "y_m": 0.0,
        }
    }
    subject.object_runtime = {
        "target": {
            "x_m": 1.0,
            "y_m": 0.0,
            "z_offset_m": 0.0,
            "yaw_deg": 0.0,
            "held": False,
            "interaction_state": "available",
        }
    }
    subject.current_pose = (0.0, 0.0)
    subject.current_yaw = 0.0
    subject.interaction_animation = None
    subject.interaction_approach = None
    subject.pending_task = None
    subject.arm_state = {"pose": "ready", "gripper": "open", "held_object": None}
    subject.vision_state = {}
    subject.status = {"mode": "ready"}
    subject.gazebo_entity_updates = {"available": True}
    subject.button_depression_m = 0.0
    subject.guided_route_active = False
    subject.guided_continue_pending = False
    subject._sync_gazebo_object = lambda _key: None
    subject._sync_gazebo_button_plunger = lambda _key: None
    subject._publish_discovery_inventory = lambda **_kwargs: {}
    subject._publish_orbital_perception = lambda: {}
    subject._publish_dynamic_outputs = lambda: None
    subject._publish_status = lambda: None
    subject._publish_zero_twist = lambda: None
    return subject


def test_contact_animation_cannot_complete_after_the_base_retreats() -> None:
    subject = _interaction_runtime("button")
    subject.current_pose = (0.4, 0.0)
    phases: list[str] = []
    completed: list[str] = []
    subject._set_action_state = lambda phase, *_args, **_kwargs: phases.append(phase)
    subject._complete_action = completed.append
    parameters = {
        "target_name": "target",
        "object_class": "button",
    }

    sim_adapter.TurtleBotHriAdapter._apply_object_interaction(
        subject, "press_button", parameters
    )
    assert subject.interaction_animation is not None
    assert subject.interaction_animation["requires_verified_contact"] is True
    assert phases[-1] == "interacting"

    subject.current_pose = (-1.0, 0.0)
    sim_adapter.TurtleBotHriAdapter._tick_interaction_animation(subject)

    assert subject.interaction_animation is None
    assert phases[-1] == "failed"
    assert completed == []
    assert subject.object_runtime["target"]["interaction_state"] == "available"
    assert subject.status["interaction_evidence"]["complete"] is False


def test_nav_dispatch_exception_cleans_every_workflow_flag(monkeypatch) -> None:
    class FakePoseStamped:
        def __init__(self) -> None:
            self.header = SimpleNamespace(frame_id="", stamp=None)
            self.pose = SimpleNamespace(
                position=SimpleNamespace(x=0.0, y=0.0),
                orientation=SimpleNamespace(x=0.0, y=0.0, z=0.0, w=0.0),
            )

    class FailingNavClient:
        @staticmethod
        def wait_for_server(*, timeout_sec: float) -> bool:
            return timeout_sec > 0.0

        @staticmethod
        def send_goal_async(_goal):  # noqa: ANN001, ANN205
            raise RuntimeError("planner transport failed")

    monkeypatch.setattr(sim_adapter, "PoseStamped", FakePoseStamped, raising=False)
    monkeypatch.setattr(
        sim_adapter,
        "NavigateToPose",
        SimpleNamespace(Goal=lambda: SimpleNamespace(pose=None)),
    )
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.nav_generation = 2
    subject.nav_cancel_pending = True
    subject.nav_cancel_deadline = 4.0
    subject.nav_request_pending = False
    subject.deferred_nav_goal = {"stale": True}
    subject.active_nav_goal = None
    subject.current_pose = None
    subject.current_yaw = None
    subject.nav_goal_deadline = 0.0
    subject.nav_goal_timeout_s = 10.0
    subject.nav_client = FailingNavClient()
    subject.nav_queue = [{"stale": True}]
    subject.pending_task = {"stale": True}
    subject.interaction_approach = {"stale": True}
    subject.interaction_animation = None
    subject.nav_dwell_until = 3.0
    subject.nav_dwell_time_s = 1.0
    subject.nav_route_name = "stale"
    subject.pending_orbital_refresh_deadline = 2.0
    subject.pending_discovery_scan = True
    subject.snapshot_target_key = "stale"
    subject.recovery_active = True
    subject.recovery_fallbacks = [{"stale": True}]
    subject.recovery_action = "return_home"
    subject.guided_route_active = False
    subject.status = {}
    subject.get_clock = lambda: SimpleNamespace(
        now=lambda: SimpleNamespace(to_msg=lambda: "stamp")
    )
    subject._publish_zero_twist = lambda: None
    subject._cancel_interaction_animation = lambda: None
    subject._clear_guided_route = lambda: None
    states: list[str] = []
    subject._set_action_state = lambda phase, *_args, **_kwargs: states.append(phase)
    subject._publish_status = lambda: None
    subject.get_logger = lambda: SimpleNamespace(warn=lambda _message: None)

    subject._dispatch_nav_goal({"x_m": 0.5, "y_m": 0.0, "yaw_deg": 0.0})

    assert states[-1] == "failed"
    assert subject.active_nav_goal is None
    assert subject.nav_request_pending is False
    assert subject.nav_cancel_pending is False
    assert subject.deferred_nav_goal is None
    assert subject.nav_queue == []
    assert subject.pending_task is None
    assert subject.interaction_approach is None
    assert subject.recovery_active is False
    assert subject.status["mode"] == "nav_error"


def _physical_interaction_subject(
    *, object_key: str, object_class: str, distance_m: float
):
    phases: list[str] = []
    completed: list[str] = []
    runtime = {
        "x_m": distance_m,
        "y_m": 0.0,
        "z_offset_m": 0.0,
        "yaw_deg": 0.0,
        "held": False,
        "interaction_state": "available",
    }
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.current_pose = (0.0, 0.0)
    subject.current_yaw = 0.0
    subject.visible_interactable_objects = {
        object_key: {
            "object_class": object_class,
            "label": object_key.replace("_", " "),
        }
    }
    subject.object_runtime = {object_key: runtime}
    subject.interaction_animation = None
    subject.interaction_approach = None
    subject.pending_task = None
    subject.arm_state = {"pose": "ready", "gripper": "open", "held_object": None}
    subject.vision_state = {}
    subject.status = {}
    subject.gazebo_entity_updates = {"available": True}
    subject.button_depression_m = 0.0
    subject.guided_route_active = False
    subject.guided_continue_pending = False
    subject._sync_gazebo_object = lambda _key: None
    subject._sync_gazebo_button_plunger = lambda _key: None
    subject._publish_discovery_inventory = lambda **_kwargs: {}
    subject._publish_orbital_perception = lambda: {}
    subject._publish_dynamic_outputs = lambda: None
    subject._publish_status = lambda: None
    subject._publish_zero_twist = lambda: None
    subject._set_action_state = lambda phase, *_args, **_kwargs: phases.append(phase)
    subject._complete_action = completed.append
    return subject, runtime, phases, completed


def _confirm_stable_gazebo_effect(subject) -> None:  # noqa: ANN001
    animation = subject.interaction_animation
    assert isinstance(animation, dict)
    target = str(animation["gazebo_effect_target"])
    effect_m = float(animation["gazebo_effect_min_m"]) + 0.01
    generation = int(animation["generation"])
    for sequence in range(1, sim_adapter.GAZEBO_EFFECT_STABLE_CONFIRMATIONS + 1):
        subject._record_interaction_gazebo_effect(
            target,
            effect_m=effect_m,
            success=True,
            generation=generation,
            sequence=sequence,
        )


def test_stale_interaction_generation_cannot_confirm_new_effect() -> None:
    subject, _runtime, _phases, _completed = _physical_interaction_subject(
        object_key="ball_orange",
        object_class="ball",
        distance_m=interaction_reach_m("push_object") - 0.01,
    )
    subject._apply_object_interaction(
        "push_object",
        {"target_name": "ball_orange", "object_class": "ball"},
    )
    animation = subject.interaction_animation
    assert isinstance(animation, dict)

    subject._record_interaction_gazebo_effect(
        "ball_orange",
        effect_m=1.0,
        success=True,
        generation=int(animation["generation"]) - 1,
        sequence=99,
    )

    assert animation["gazebo_effect_confirmations"] == 0
    assert animation["gazebo_effect_confirmed"] is False


def test_gazebo_set_success_needs_matching_readback_before_confirmation(
    monkeypatch,
) -> None:
    class FakeGetEntityState:
        class Request:
            def __init__(self) -> None:
                self.name = ""
                self.reference_frame = ""

    class PendingReadback:
        def __init__(self) -> None:
            self.callback = None

        def add_done_callback(self, callback) -> None:  # noqa: ANN001
            self.callback = callback

    class ReadbackClient:
        def __init__(self) -> None:
            self.requests: list[object] = []
            self.pending: list[PendingReadback] = []

        @staticmethod
        def service_is_ready() -> bool:
            return True

        def call_async(self, request):  # noqa: ANN001, ANN201
            pending = PendingReadback()
            self.requests.append(request)
            self.pending.append(pending)
            return pending

    class Future:
        def __init__(self, response) -> None:  # noqa: ANN001
            self.response = response

        def result(self):  # noqa: ANN201
            return self.response

    def readback_response(x_m: float):  # noqa: ANN202
        point = SimpleNamespace(x=x_m, y=0.0, z=0.0)
        return SimpleNamespace(
            success=True,
            state=SimpleNamespace(pose=SimpleNamespace(position=point)),
        )

    monkeypatch.setattr(
        sim_adapter, "GetEntityState", FakeGetEntityState, raising=False
    )
    subject, _runtime, _phases, _completed = _physical_interaction_subject(
        object_key="ball_orange",
        object_class="ball",
        distance_m=interaction_reach_m("push_object") - 0.01,
    )
    subject._apply_object_interaction(
        "push_object",
        {"target_name": "ball_orange", "object_class": "ball"},
    )
    animation = subject.interaction_animation
    assert isinstance(animation, dict)
    readback_client = ReadbackClient()
    subject.gazebo_readback_client = readback_client
    context = {
        "generation": int(animation["generation"]),
        "sequence": 1,
        "expected_pose": (0.10, 0.0, 0.0),
        "origin_pose": (0.0, 0.0, 0.0),
    }

    subject._record_gazebo_update(
        "ball_orange",
        Future(SimpleNamespace(success=True, status_message="applied")),
        effect_context=context,
    )

    assert animation["gazebo_effect_confirmations"] == 0
    assert readback_client.requests[0].name == "tfg_object_ball_orange"
    callback = readback_client.pending[0].callback
    assert callback is not None
    callback(Future(readback_response(0.30)))
    assert animation["gazebo_effect_confirmations"] == 0

    subject._record_gazebo_readback(
        "ball_orange",
        Future(readback_response(float("nan"))),
        context={**context, "sequence": 2},
    )
    assert animation["gazebo_effect_confirmations"] == 0
    assert "pose finita" in subject.gazebo_entity_updates["last_message"]

    for sequence in (3, 4):
        subject._record_gazebo_readback(
            "ball_orange",
            Future(readback_response(0.10)),
            context={**context, "sequence": sequence},
        )

    assert animation["gazebo_effect_confirmations"] == 2
    assert animation["gazebo_effect_confirmed"] is True


def test_release_rejects_a_target_different_from_the_held_object() -> None:
    subject, bottle, phases, completed = _physical_interaction_subject(
        object_key="bottle_green",
        object_class="bottle",
        distance_m=0.4,
    )
    subject.visible_interactable_objects["ball_orange"] = {
        "object_class": "ball",
        "label": "ball orange",
    }
    subject.object_runtime["ball_orange"] = {
        "x_m": 0.8,
        "y_m": 0.0,
        "held": False,
    }
    bottle.update(
        {
            "held": True,
            "z_offset_m": 0.48,
            "interaction_state": "held",
        }
    )
    subject.arm_state.update(
        {"pose": "carry", "gripper": "closed", "held_object": "bottle_green"}
    )

    subject._start_object_release(
        {"target_name": "ball_orange", "object_class": "ball"}
    )

    assert subject.interaction_animation is None
    assert subject.arm_state["held_object"] == "bottle_green"
    assert subject.arm_state["gripper"] == "closed"
    assert bottle["held"] is True
    assert phases == ["blocked"]
    assert completed == []


def test_interaction_outside_contact_tolerance_never_starts_or_completes() -> None:
    reach_m = interaction_reach_m("push_object")
    subject, _runtime, phases, completed = _physical_interaction_subject(
        object_key="ball_orange",
        object_class="ball",
        distance_m=reach_m + INTERACTION_REACH_TOLERANCE_M + 0.01,
    )

    subject._apply_object_interaction(
        "push_object",
        {"target_name": "ball_orange", "object_class": "ball"},
    )

    assert subject.interaction_animation is None
    assert subject.pending_task is None
    assert subject.status["interaction_proximity"]["verified"] is False
    assert phases == ["failed"]
    assert completed == []


def test_button_press_starts_only_with_verified_near_proximity() -> None:
    reach_m = interaction_reach_m("press_button")
    subject, _runtime, phases, completed = _physical_interaction_subject(
        object_key="button_red",
        object_class="button",
        distance_m=reach_m + INTERACTION_REACH_TOLERANCE_M - 0.001,
    )

    subject._apply_object_interaction(
        "press_button",
        {"target_name": "button_red", "object_class": "button"},
    )

    assert subject.interaction_animation is not None
    assert subject.status["interaction_proximity"]["verified"] is True
    assert subject.status["interaction_proximity"]["source"] == "simulation_odom"
    assert phases == ["interacting"]
    assert completed == []


@pytest.mark.parametrize(
    ("action", "object_key", "object_class"),
    [
        ("push_object", "ball_orange", "ball"),
        ("press_button", "button_red", "button"),
    ],
)
def test_push_and_press_wait_for_two_gazebo_effect_confirmations(
    monkeypatch, action: str, object_key: str, object_class: str
) -> None:
    reach_m = interaction_reach_m(action)
    subject, _runtime, _phases, completed = _physical_interaction_subject(
        object_key=object_key,
        object_class=object_class,
        distance_m=reach_m - 0.01,
    )
    clock = 300.0
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: clock)
    subject._apply_object_interaction(
        action,
        {"target_name": object_key, "object_class": object_class},
    )

    clock += interaction_duration_s(action) + 0.01
    subject._tick_interaction_animation()
    assert subject.interaction_animation is not None
    assert subject.status["mode"] == "awaiting_gazebo_effect"
    assert subject.status["interaction_evidence"]["complete"] is False

    animation = subject.interaction_animation
    assert isinstance(animation, dict)
    target = str(animation["gazebo_effect_target"])
    effect_m = float(animation["gazebo_effect_min_m"]) + 0.01
    subject._record_interaction_gazebo_effect(
        target,
        effect_m=effect_m,
        success=True,
        generation=int(animation["generation"]),
        sequence=1,
    )
    subject._tick_interaction_animation()
    assert subject.interaction_animation is not None
    assert completed == []

    subject._record_interaction_gazebo_effect(
        target,
        effect_m=effect_m,
        success=True,
        generation=int(animation["generation"]),
        sequence=2,
    )
    subject._tick_interaction_animation()

    assert subject.interaction_animation is None
    assert subject.status["mode"] == "ready"
    assert completed == [action]
    assert subject.status["interaction_evidence"]["complete"] is True
    assert subject.status["interaction_evidence"]["d1_contact_evidence"] is False


def test_gazebo_effect_timeout_cleans_interaction_without_completion(
    monkeypatch,
) -> None:
    action = "push_object"
    reach_m = interaction_reach_m(action)
    subject, runtime, phases, completed = _physical_interaction_subject(
        object_key="ball_orange",
        object_class="ball",
        distance_m=reach_m - 0.01,
    )
    clock = 400.0
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: clock)
    subject._apply_object_interaction(
        action,
        {"target_name": "ball_orange", "object_class": "ball"},
    )

    clock += (
        interaction_duration_s(action)
        + sim_adapter.GAZEBO_EFFECT_CONFIRMATION_TIMEOUT_S
        + 0.01
    )
    subject._tick_interaction_animation()

    assert subject.interaction_animation is None
    assert subject.interaction_approach is None
    assert subject.pending_task is None
    assert subject.status["mode"] == "interaction_failed"
    assert subject.status["interaction_evidence"]["failure_reason"] == (
        "gazebo_effect_timeout"
    )
    assert runtime["interaction_state"] == "available"
    assert phases[-1] == "failed"
    assert completed == []


def test_grasp_then_release_places_and_detaches_object(monkeypatch) -> None:
    reach_m = interaction_reach_m("grasp_object")
    subject, runtime, _phases, completed = _physical_interaction_subject(
        object_key="bottle_green",
        object_class="bottle",
        distance_m=reach_m - 0.01,
    )
    clock = 100.0
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: clock)

    subject._apply_object_interaction(
        "grasp_object",
        {"target_name": "bottle_green", "object_class": "bottle"},
    )
    clock += interaction_duration_s("grasp_object") + 0.01
    subject._tick_interaction_animation()
    _confirm_stable_gazebo_effect(subject)
    subject._tick_interaction_animation()

    assert runtime["held"] is True
    assert runtime["z_offset_m"] > 0.0
    assert subject.arm_state["held_object"] == "bottle_green"

    subject._start_object_release(
        {"target_name": "bottle_green", "object_class": "bottle"}
    )
    clock += interaction_duration_s("release_object") + 0.01
    subject._tick_interaction_animation()
    _confirm_stable_gazebo_effect(subject)
    subject._tick_interaction_animation()

    assert runtime["held"] is False
    assert runtime["z_offset_m"] == 0.0
    assert runtime["interaction_state"] == "available"
    assert subject.arm_state["held_object"] is None
    assert subject.arm_state["gripper"] == "open"
    assert completed == ["grasp_object", "gripper_open"]


def test_marker_sample_is_registered_carried_and_released(monkeypatch) -> None:
    subject, _runtime, phases, completed = _physical_interaction_subject(
        object_key="bottle_green",
        object_class="bottle",
        distance_m=interaction_reach_m("grasp_object") - 0.01,
    )
    clock = 200.0
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: clock)

    sample_key = subject._hold_marker_sample("23")
    sample = subject.object_runtime[sample_key]

    assert sample_key == "sample_23"
    assert sample["virtual_marker_sample"] is True
    assert sample["held"] is True
    assert subject.arm_state["held_object"] == "sample_23"

    subject._start_object_release({})
    assert subject.interaction_animation["requires_gazebo_effect"] is False
    clock += interaction_duration_s("release_object") + 0.01
    subject._tick_interaction_animation()

    assert sample["held"] is False
    assert sample["z_offset_m"] == 0.0
    assert sample["interaction_state"] == "available"
    assert subject.arm_state["held_object"] is None
    assert subject.arm_state["gripper"] == "open"
    assert phases[-1] == "interacting"
    assert completed == ["gripper_open"]


def test_push_completion_does_not_detach_another_held_object(monkeypatch) -> None:
    duration = interaction_duration_s("push_object")
    subject, ball, _phases, _completed = _physical_interaction_subject(
        object_key="ball_orange",
        object_class="ball",
        distance_m=interaction_reach_m("push_object") - 0.01,
    )
    subject.object_runtime["bottle_green"] = {
        "x_m": 0.32,
        "y_m": 0.0,
        "z_offset_m": 0.48,
        "yaw_deg": 0.0,
        "held": True,
        "interaction_state": "held",
    }
    subject.arm_state.update(
        {"pose": "carry", "gripper": "closed", "held_object": "bottle_green"}
    )
    subject.interaction_animation = {
        "action": "push_object",
        "object_key": "ball_orange",
        "started_at": 100.0,
        "start_x_m": float(ball["x_m"]),
        "start_y_m": float(ball["y_m"]),
        "push_dx_m": 0.42,
        "push_dy_m": 0.0,
        "last_phase": "accepted",
    }
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: 100.0 + duration + 0.01)

    subject._tick_interaction_animation()

    assert subject.arm_state["held_object"] == "bottle_green"
    assert subject.object_runtime["bottle_green"]["held"] is True


def test_two_completed_pushes_leave_runtime_ready_for_more(monkeypatch) -> None:
    reach_m = interaction_reach_m("push_object")
    subject, runtime, _phases, completed = _physical_interaction_subject(
        object_key="ball_orange",
        object_class="ball",
        distance_m=reach_m - 0.01,
    )
    clock = 200.0
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: clock)

    for _ in range(2):
        subject.current_pose = (float(runtime["x_m"]) - reach_m + 0.01, 0.0)
        subject._apply_object_interaction(
            "push_object",
            {"target_name": "ball_orange", "object_class": "ball"},
        )
        assert subject.interaction_animation is not None
        _confirm_stable_gazebo_effect(subject)
        clock += interaction_duration_s("push_object") + 0.01
        subject._tick_interaction_animation()
        assert subject.interaction_animation is None
        assert subject.pending_task is None

    assert completed == ["push_object", "push_object"]
    assert subject.status["mode"] == "ready"


def test_repeated_push_while_contact_active_keeps_original_task_identity() -> None:
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.action_sequence = 3
    subject.active_action_id = "sim-000003"
    subject.active_command_id = "push-1"
    subject.active_action_started_at = "2026-07-21T10:00:00+00:00"
    subject.active_action = "push_object"
    subject.active_target = "object"
    subject.current_action_state = {"phase": "interacting", "action": "push_object"}
    subject.interaction_approach = None
    subject.interaction_animation = {"action": "push_object"}
    subject.recovery_active = False
    subject.recovery_fallbacks = []
    subject.recovery_action = None
    subject.guided_route_active = False
    subject.nav_queue = []
    subject.status = {}
    states: list[str] = []
    subject._set_action_state = lambda phase, *_args, **_kwargs: states.append(phase)
    subject._publish_dynamic_outputs = lambda: None
    subject._publish_status = lambda: None
    command = SimpleNamespace(
        action="push_object",
        target="object",
        command_id="push-2",
        parameters_json='{"target_name":"ball_orange","object_class":"ball"}',
    )

    subject._execute(command)

    assert subject.action_sequence == 3
    assert subject.active_command_id == "push-1"
    assert subject.interaction_animation == {"action": "push_object"}
    assert states == ["interacting"]


def test_recovery_rejection_advances_instead_of_leaving_abort_blocked() -> None:
    class RejectedGoal:
        accepted = False

    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.nav_generation = 7
    subject.nav_request_generation = 7
    subject.nav_request_pending = True
    subject.nav_goal_deadline = 10.0
    subject.recovery_active = True
    subject.recovery_action = "emergency_abort_to_safe_zone"
    subject.recovery_fallbacks = [
        {"x_m": -2.6, "y_m": -0.5, "yaw_deg": 0.0, "label": "safe B"}
    ]
    subject.status = {}
    sent: list[dict[str, object]] = []
    states: list[str] = []
    subject._send_nav_goal = sent.append
    subject._set_action_state = lambda phase, *_args, **_kwargs: states.append(phase)
    subject._publish_status = lambda: None
    future = SimpleNamespace(result=lambda: RejectedGoal())

    subject._goal_response_callback(future, 7)

    assert sent == [{"x_m": -2.6, "y_m": -0.5, "yaw_deg": 0.0, "label": "safe B"}]
    assert subject.recovery_active is True
    assert subject.recovery_fallbacks == []
    assert "failed" not in states


def test_abort_safe_goal_dispatches_after_cancel_timeout(monkeypatch) -> None:
    dispatched: list[dict[str, object]] = []
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.nav_cancel_pending = True
    subject.nav_cancel_deadline = 5.0
    subject.nav_request_pending = True
    subject.nav_request_generation = 4
    subject.deferred_nav_goal = {
        "x_m": -2.0,
        "y_m": -0.5,
        "label": "safe zone",
    }
    subject.active_nav_goal = None
    subject.nav_goal_deadline = 0.0
    subject.status = {}
    subject._dispatch_nav_goal = dispatched.append
    subject._publish_status = lambda: None
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: 5.1)

    subject._tick_nav_timeout()

    assert dispatched == [{"x_m": -2.0, "y_m": -0.5, "label": "safe zone"}]
    assert subject.nav_cancel_pending is False
    assert subject.nav_request_pending is False
    assert subject.nav_request_generation == 0
    assert subject.deferred_nav_goal is None


def test_emergency_abort_waits_for_terminal_then_releases_runtime_for_new_order() -> (
    None
):
    """An abort handoff must never overlap goals or strand the next command."""

    class PendingResult:
        def __init__(self) -> None:
            self.callback = None

        def add_done_callback(self, callback) -> None:  # noqa: ANN001
            self.callback = callback

    class ActiveGoal:
        def __init__(self, result: PendingResult) -> None:
            self.result = result
            self.cancel_calls = 0

        def cancel_goal_async(self) -> None:
            self.cancel_calls += 1

        def get_result_async(self) -> PendingResult:
            return self.result

    terminal = PendingResult()
    active_goal = ActiveGoal(terminal)
    dispatched: list[dict[str, object]] = []
    phases: list[str] = []
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.nav_generation = 4
    subject.active_nav_goal = active_goal
    subject.active_nav_goal_generation = 4
    subject.active_nav_result_future = terminal
    subject.nav_request_pending = False
    subject.nav_request_generation = 0
    subject.nav_cancel_pending = False
    subject.nav_cancel_owner_generation = 0
    subject.nav_cancel_source_generation = 0
    subject.nav_cancel_deadline = 0.0
    subject.nav_cancel_timeout_s = 2.0
    subject.nav_goal_deadline = 30.0
    subject.nav_progress_pose = None
    subject.nav_progress_yaw = None
    subject.nav_progress_at = 0.0
    subject.deferred_nav_goal = None
    subject.nav_queue = []
    subject.pending_task = None
    subject.pending_execution_result = None
    subject.pending_execution_deadline = 0.0
    subject.interaction_approach = None
    subject.interaction_animation = None
    subject.interaction_generation = 0
    subject.object_runtime = {}
    subject.arm_state = {}
    subject.visible_interactable_objects = {}
    subject.button_depression_m = 0.0
    subject.nav_dwell_until = 0.0
    subject.nav_dwell_time_s = 0.0
    subject.nav_route_name = "patrol"
    subject.pending_orbital_refresh_deadline = 0.0
    subject.pending_discovery_scan = False
    subject.snapshot_target_key = None
    subject.guided_route_active = False
    subject.guided_route_id = None
    subject.guided_route_total = 0
    subject.guided_route_index = -1
    subject.guided_current_waypoint = None
    subject.guided_transit_active = False
    subject.guided_continue_pending = False
    subject.recovery_active = False
    subject.recovery_fallbacks = []
    subject.recovery_action = None
    subject.recovery_deadline = 0.0
    subject.motion_twist = None
    subject.motion_kind = None
    subject.status = {}
    subject.action_sequence = 5
    subject.active_action_id = "sim-000005"
    subject.active_command_id = "patrol-1"
    subject.active_action_started_at = "old"
    subject.active_action = "patrol_route"
    subject.active_target = "route"
    subject.current_action_state = {"phase": "navigating", "action": "patrol_route"}
    subject._dispatch_nav_goal = lambda goal: dispatched.append(dict(goal))
    subject._publish_zero_twist = lambda: None
    subject._publish_status = lambda: None
    subject._sync_gazebo_object = lambda _key: None
    subject._sync_gazebo_button_plunger = lambda _key: None
    subject._set_action_state = lambda phase, *_args, **_kwargs: (
        phases.append(phase),
        setattr(subject, "current_action_state", {"phase": phase}),
    )

    subject._emergency_abort_to_safe_zone()

    assert active_goal.cancel_calls == 1
    assert terminal.callback is not None
    assert dispatched == []
    assert subject.nav_cancel_pending is True
    assert subject.deferred_nav_goal is not None

    terminal.callback(SimpleNamespace(result=lambda: SimpleNamespace(status=5)))

    assert subject.nav_cancel_pending is False
    assert subject.deferred_nav_goal is None
    assert len(dispatched) == 1

    subject.recovery_fallbacks = []
    subject._advance_recovery(0)

    assert subject.recovery_active is False
    assert phases[-1] == "canceled"
    assert (
        subject._prepare_action_identity(
            SimpleNamespace(action="move_forward", target="base", command_id="move-2")
        )
        is False
    )
    assert subject.active_command_id == "move-2"
    assert subject.active_action == "move_forward"


def test_navigation_timeout_clears_terminal_workflow_state(monkeypatch) -> None:
    canceled: list[str] = []

    class Goal:
        def cancel_goal_async(self) -> None:
            canceled.append("goal")

    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.nav_cancel_pending = False
    subject.nav_cancel_deadline = 0.0
    subject.nav_request_pending = False
    subject.nav_request_generation = 0
    subject.deferred_nav_goal = {"stale": True}
    subject.active_nav_goal = Goal()
    subject.nav_goal_deadline = 2.0
    subject.nav_generation = 3
    subject.nav_cancel_timeout_s = 1.0
    subject.recovery_active = False
    subject.recovery_action = None
    subject.recovery_fallbacks = []
    subject.active_action = "patrol_route"
    subject.nav_queue = [{"stale": True}]
    subject.pending_task = {"stale": True}
    subject.interaction_approach = {"stale": True}
    subject.interaction_animation = {"stale": True}
    subject.nav_dwell_until = 2.0
    subject.nav_dwell_time_s = 1.0
    subject.nav_route_name = "inspection"
    subject.pending_orbital_refresh_deadline = 3.0
    subject.pending_discovery_scan = True
    subject.snapshot_target_key = "stale"
    subject.guided_route_active = True
    subject.status = {}
    subject._retry_interaction_navigation = lambda _reason: False
    subject._continue_exploration_after_failure = lambda _reason: False
    subject._publish_zero_twist = lambda: None
    subject._cancel_interaction_animation = lambda: setattr(
        subject, "interaction_animation", None
    )
    subject._clear_guided_route = lambda: setattr(subject, "guided_route_active", False)
    phases: list[str] = []
    subject._set_action_state = lambda phase, *_args, **_kwargs: phases.append(phase)
    subject._publish_status = lambda: None
    subject.get_logger = lambda: SimpleNamespace(warn=lambda _message: None)
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: 4.0)

    subject._tick_nav_timeout()

    assert canceled == ["goal"]
    assert subject.active_nav_goal is None
    assert subject.nav_cancel_pending is False
    assert subject.deferred_nav_goal is None
    assert subject.nav_queue == []
    assert subject.pending_task is None
    assert subject.interaction_approach is None
    assert subject.interaction_animation is None
    assert subject.nav_route_name is None
    assert subject.pending_orbital_refresh_deadline == 0.0
    assert subject.pending_discovery_scan is False
    assert subject.snapshot_target_key is None
    assert phases[-1] == "timed_out"


def test_late_failed_goal_response_cannot_overwrite_the_next_task() -> None:
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.nav_generation = 9
    subject.nav_request_generation = 9
    subject.nav_request_pending = True
    subject.nav_goal_deadline = 20.0
    subject.status = {"mode": "nav2", "last_message": "new task"}
    states: list[str] = []
    subject._set_action_state = lambda phase, *_args, **_kwargs: states.append(phase)
    subject._publish_status = lambda: None

    def fail() -> None:
        raise RuntimeError("late old request failure")

    subject._goal_response_callback(SimpleNamespace(result=fail), 8)

    assert subject.nav_request_pending is True
    assert subject.nav_goal_deadline == 20.0
    assert subject.status == {"mode": "nav2", "last_message": "new task"}
    assert states == []


def test_stale_accepted_goal_does_not_mutate_new_goal_cancel_state() -> None:
    class PendingResult:
        def __init__(self) -> None:
            self.callback = None

        def add_done_callback(self, callback) -> None:  # noqa: ANN001
            self.callback = callback

    class StaleGoal:
        accepted = True

        def __init__(self) -> None:
            self.cancel_calls = 0
            self.result = PendingResult()

        def cancel_goal_async(self) -> None:
            self.cancel_calls += 1

        def get_result_async(self):  # noqa: ANN201
            return self.result

    stale_goal = StaleGoal()
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.nav_generation = 12
    subject.nav_request_generation = 12
    subject.nav_request_pending = True
    subject.nav_cancel_pending = False
    subject.nav_cancel_deadline = 77.0
    subject.deferred_nav_goal = None
    subject.active_nav_goal = object()
    subject.get_logger = lambda: SimpleNamespace(warn=lambda _message: None)

    subject._goal_response_callback(SimpleNamespace(result=lambda: stale_goal), 11)

    assert stale_goal.cancel_calls == 1
    assert subject.nav_request_pending is True
    assert subject.nav_request_generation == 12
    assert subject.nav_cancel_pending is False
    assert subject.nav_cancel_deadline == 77.0


def test_cancel_timeout_closes_busy_action_as_terminal(monkeypatch) -> None:
    phases: list[str] = []
    zero_twists: list[bool] = []
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.nav_cancel_pending = True
    subject.nav_cancel_deadline = 5.0
    subject.nav_request_pending = True
    subject.nav_request_generation = 4
    subject.deferred_nav_goal = None
    subject.active_nav_goal = None
    subject.nav_goal_deadline = 0.0
    subject.current_action_state = {"phase": "preempting"}
    subject.status = {}
    subject._publish_zero_twist = lambda: zero_twists.append(True)
    subject._set_action_state = lambda phase, *_args, **_kwargs: phases.append(phase)
    subject._publish_status = lambda: None
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: 5.1)

    subject._tick_nav_timeout()

    assert phases == ["canceled"]
    assert zero_twists == [True]
    assert subject.status["mode"] == "ready"
    assert subject.nav_request_pending is False


def test_cancel_timeout_tolerates_missing_action_state(monkeypatch) -> None:
    phases: list[str] = []
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.nav_cancel_pending = True
    subject.nav_cancel_deadline = 5.0
    subject.nav_request_pending = True
    subject.nav_request_generation = 4
    subject.deferred_nav_goal = None
    subject.active_nav_goal = None
    subject.nav_goal_deadline = 0.0
    subject.current_action_state = None
    subject.status = {}
    subject._publish_zero_twist = lambda: None
    subject._set_action_state = lambda phase, *_args, **_kwargs: phases.append(phase)
    subject._publish_status = lambda: None
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: 5.1)

    subject._tick_nav_timeout()

    assert phases == []
    assert subject.status["mode"] == "ready"
    assert subject.nav_cancel_pending is False


def test_sim_perception_heartbeat_keeps_inventory_and_health_fresh(monkeypatch) -> None:
    class Message:
        def __init__(self) -> None:
            self.data = ""

    published: list[str] = []
    inventory_heartbeats: list[str] = []
    clock = 99.0
    monkeypatch.setattr(sim_adapter, "String", Message, raising=False)
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: clock)
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.perception_heartbeat_period_s = (
        sim_adapter.SIM_PERCEPTION_HEARTBEAT_PERIOD_S
    )
    subject.perception_heartbeat_deadline = 100.0
    subject.latest_orbital_image = object()
    subject.latest_orbital_image_received_at = clock
    subject.scenario_name = "lab_interaction"
    subject.perception_health_pub = SimpleNamespace(
        publish=lambda msg: published.append(msg.data)
    )

    def inventory(
        *, available: bool, scan_state: str, reason: str
    ) -> dict[str, object]:
        assert available is True
        assert reason == ""
        inventory_heartbeats.append(scan_state)
        return {
            "updated_at": f"heartbeat-{clock:.1f}",
            "detections": [{"object_id": "ball_orange"}],
        }

    subject._publish_discovery_inventory = inventory

    subject._tick_perception_heartbeat()
    assert published == []

    clock = 100.0
    subject.latest_orbital_image_received_at = clock
    subject._tick_perception_heartbeat()
    first_deadline = subject.perception_heartbeat_deadline

    clock = 100.5
    subject._tick_perception_heartbeat()
    assert len(published) == 1

    clock = 101.1
    subject.latest_orbital_image_received_at = clock
    subject._tick_perception_heartbeat()

    payloads = [sim_adapter.json.loads(payload) for payload in published]
    assert inventory_heartbeats == ["orbital_live", "orbital_live"]
    assert [payload["updated_at"] for payload in payloads] == [
        "heartbeat-100.0",
        "heartbeat-101.1",
    ]
    assert all(payload["state"] == "ready" for payload in payloads)
    assert all(payload["motion_target_ready"] is True for payload in payloads)
    assert first_deadline == pytest.approx(101.0)
    assert subject.perception_heartbeat_deadline == pytest.approx(102.1)


def test_perception_heartbeat_invalidates_stale_inventory_and_recovers(
    monkeypatch,
) -> None:
    class Message:
        def __init__(self) -> None:
            self.data = ""

    clock = 20.0
    inventory_calls: list[dict[str, object]] = []
    health_payloads: list[dict[str, object]] = []
    monkeypatch.setattr(sim_adapter, "String", Message, raising=False)
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: clock)
    subject = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    subject.latest_orbital_image = None
    subject.latest_orbital_image_received_at = 0.0
    subject.discovery_scan_complete = True
    subject.scenario_name = "lab_discovery"
    subject.perception_heartbeat_period_s = 1.0
    subject.perception_heartbeat_deadline = 0.0
    subject.perception_health_pub = SimpleNamespace(
        publish=lambda msg: health_payloads.append(sim_adapter.json.loads(msg.data))
    )

    def inventory(**kwargs) -> dict[str, object]:  # noqa: ANN003
        inventory_calls.append(dict(kwargs))
        return {
            "updated_at": f"heartbeat-{clock}",
            "detections": (
                [{"object_id": "ball_orange"}] if kwargs["available"] else []
            ),
        }

    subject._publish_discovery_inventory = inventory

    subject._publish_orbital_perception()
    assert inventory_calls[-1]["available"] is False
    assert inventory_calls[-1]["scan_state"] == "camera_unavailable"
    assert subject.discovery_scan_complete is False
    assert health_payloads[-1]["state"] == "unavailable"

    subject.latest_orbital_image = object()
    subject.latest_orbital_image_received_at = clock
    subject._publish_orbital_perception()
    assert inventory_calls[-1]["available"] is True
    assert inventory_calls[-1]["scan_state"] == "orbital_live"
    assert subject.discovery_scan_complete is True
    assert health_payloads[-1]["state"] == "ready"
