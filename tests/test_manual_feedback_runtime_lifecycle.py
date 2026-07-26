from __future__ import annotations

import math
from types import SimpleNamespace

from mock_hw import turtlebot_sim_adapter as sim_adapter


class _Publisher:
    def __init__(self) -> None:
        self.messages: list[object] = []

    def publish(self, message: object) -> None:
        self.messages.append(message)


class _CancelableGoal:
    def __init__(self) -> None:
        self.cancel_calls = 0

    def cancel_goal_async(self) -> None:
        self.cancel_calls += 1


class _ResultFuture:
    def __init__(self) -> None:
        self.callbacks: list[object] = []

    def add_done_callback(self, callback) -> None:  # noqa: ANN001
        self.callbacks.append(callback)

    def finish(self, status: int) -> None:
        completed = SimpleNamespace(result=lambda: SimpleNamespace(status=status))
        for callback in list(self.callbacks):
            callback(completed)


class _AsyncCancelableGoal(_CancelableGoal):
    def __init__(self) -> None:
        super().__init__()
        self.result_future = _ResultFuture()

    def get_result_async(self) -> _ResultFuture:
        return self.result_future


def _command(
    action: str,
    *,
    command_id: str,
    target: str = "base",
    parameters_json: str = "{}",
) -> SimpleNamespace:
    return SimpleNamespace(
        action=action,
        command_id=command_id,
        target=target,
        parameters_json=parameters_json,
    )


def _runtime() -> sim_adapter.TurtleBotHriAdapter:
    adapter = sim_adapter.TurtleBotHriAdapter.__new__(sim_adapter.TurtleBotHriAdapter)
    adapter.action_sequence = 3
    adapter.active_action_id = "sim-000003"
    adapter.active_command_id = "cmd-active"
    adapter.active_action_started_at = "2026-07-24T10:00:00+00:00"
    adapter.active_action = "patrol_route"
    adapter.active_target = "base"
    adapter.current_action_state = {
        "phase": "navigating",
        "action": "patrol_route",
    }
    adapter.scenario_name = "lab_semantic"
    adapter.status = {
        "mode": "nav2",
        "last_goal": {"x_m": 2.0, "y_m": 0.0},
        "last_message": "Navegando.",
    }

    adapter.nav_generation = 2
    adapter.active_nav_goal = None
    adapter.nav_request_pending = False
    adapter.nav_request_generation = 0
    adapter.nav_cancel_pending = False
    adapter.nav_cancel_deadline = 0.0
    adapter.nav_cancel_timeout_s = 1.0
    adapter.cancel_navigation_emits_terminal_state = False
    adapter.auto_recover_home_on_failure = True
    adapter.nav_goal_deadline = 0.0
    adapter.nav_goal_timeout_s = 60.0
    adapter.nav_no_progress_timeout_s = 5.0
    adapter.nav_progress_pose = None
    adapter.nav_progress_yaw = None
    adapter.nav_progress_at = 0.0
    adapter.deferred_nav_goal = None
    adapter.nav_queue = []
    adapter.pending_task = None
    adapter.nav_dwell_until = 0.0
    adapter.nav_dwell_time_s = 0.0
    adapter.nav_route_name = None

    adapter.guided_route_active = False
    adapter.guided_route_id = None
    adapter.last_completed_guided_route_id = None
    adapter.guided_route_total = 0
    adapter.guided_route_index = -1
    adapter.guided_current_waypoint = None
    adapter.guided_transit_active = False
    adapter.guided_continue_pending = False

    adapter.recovery_active = False
    adapter.recovery_fallbacks = []
    adapter.recovery_action = None
    adapter.recovery_deadline = 0.0
    adapter.pending_orbital_refresh_deadline = 0.0
    adapter.pending_discovery_scan = False
    adapter.pending_execution_result = None
    adapter.pending_execution_deadline = 0.0
    adapter.snapshot_target_key = None

    adapter.motion_twist = None
    adapter.motion_kind = None
    adapter.motion_start_pose = None
    adapter.motion_start_yaw = None
    adapter.motion_last_yaw = None
    adapter.motion_accumulated_rotation = 0.0
    adapter.motion_target = 0.0
    adapter.motion_timeout = 0.0
    adapter.linear_speed = 0.16
    adapter.angular_speed = 0.55
    adapter.max_linear_speed = 0.18
    adapter.max_angular_speed = 0.6

    adapter.current_pose = (0.0, 0.0)
    adapter.current_yaw = 0.0
    adapter.interaction_approach = None
    adapter.interaction_animation = None
    adapter.interaction_generation = 0
    adapter.object_runtime = {}
    adapter.visible_interactable_objects = {}
    adapter.visible_semantic_obstacles = []
    adapter.arm_state = {
        "pose": "stowed",
        "gripper": "closed",
        "held_object": None,
    }
    adapter.button_depression_m = 0.0
    adapter.vision_state = {"mode": "mock_ready"}
    adapter.gazebo_entity_updates = {}
    adapter.discovery_scan_complete = True
    adapter.discovery_inventory_revision = None

    adapter.cmd_vel_pub = _Publisher()
    adapter.action_state_pub = _Publisher()
    adapter._publish_status = lambda: None
    adapter._publish_dynamic_outputs = lambda: None
    adapter._sync_gazebo_object = lambda _key: None
    adapter._sync_gazebo_button_plunger = lambda _key: None
    adapter._publish_orbital_perception = lambda: {"detections": []}
    adapter.get_logger = lambda: SimpleNamespace(
        info=lambda _message: None,
        warn=lambda _message: None,
        error=lambda _message: None,
    )
    return adapter


def test_no_progress_failure_status_then_return_home_is_reusable(monkeypatch) -> None:
    now = [10.0]
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: now[0])
    adapter = _runtime()
    stuck_goal = _CancelableGoal()
    adapter.active_nav_goal = stuck_goal
    adapter.nav_goal_deadline = 100.0
    adapter.nav_progress_pose = (0.0, 0.0)
    adapter.nav_progress_yaw = 0.0
    adapter.nav_progress_at = 1.0
    adapter.nav_queue = [{"x_m": 3.0, "y_m": 0.0}]
    adapter.pending_task = {"action": "inspect"}
    adapter.guided_route_active = True
    adapter.guided_route_id = "guided_objects"
    adapter.guided_route_total = 4
    adapter.guided_route_index = 0
    adapter.guided_current_waypoint = {"target_name": "ball_orange"}
    dispatched: list[dict[str, object]] = []
    adapter._dispatch_nav_goal = lambda goal: dispatched.append(dict(goal))

    adapter._tick_nav_timeout()

    assert stuck_goal.cancel_calls == 1
    assert adapter.current_action_state["phase"] == "preempting"
    assert adapter.current_action_state["nav2_status"] == "no_progress"
    assert adapter.current_action_state["can_accept_normal_command"] is False
    assert adapter.nav_queue == []
    assert adapter.pending_task is None
    assert adapter.guided_route_active is False
    assert adapter.motion_twist is None
    assert adapter.nav_cancel_pending is False
    assert adapter.recovery_active is True
    assert dispatched

    adapter._execute(
        _command("report_status", command_id="cmd-status", target="system")
    )
    assert adapter.current_action_state["phase"] == "preempting"
    assert adapter.active_action == "patrol_route"
    assert adapter.recovery_active is True
    status_event = adapter.action_state_pub.messages[-1].data
    assert '"action": "report_status"' in status_event
    assert '"phase": "completed"' in status_event

    adapter._execute(_command("return_home", command_id="cmd-home"))
    assert adapter.recovery_active is True
    assert adapter.deferred_nav_goal is None
    assert adapter.active_action == "return_home"
    assert adapter.nav_cancel_pending is False
    assert len(dispatched) == 2


def test_status_does_not_cancel_an_active_interaction() -> None:
    adapter = _runtime()
    animation = {
        "action": "grasp_object",
        "object_key": "bottle_green",
        "generation": 9,
    }
    adapter.interaction_animation = animation
    adapter.active_action = "grasp_object"
    adapter.current_action_state = {
        "phase": "interacting",
        "action": "grasp_object",
    }

    adapter._execute(
        _command("report_status", command_id="cmd-status", target="system")
    )

    assert adapter.interaction_animation is animation
    assert adapter.active_action == "grasp_object"
    assert adapter.current_action_state == {
        "phase": "interacting",
        "action": "grasp_object",
    }
    status_event = adapter.action_state_pub.messages[-1].data
    assert '"action": "report_status"' in status_event
    assert '"phase": "completed"' in status_event


def test_stop_releases_route_and_accepts_a_new_navigation(monkeypatch) -> None:
    now = [20.0]
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: now[0])
    adapter = _runtime()
    old_goal = _CancelableGoal()
    adapter.active_nav_goal = old_goal
    adapter.nav_goal_deadline = 80.0
    adapter.nav_queue = [{"x_m": 1.0, "y_m": 1.0}]
    adapter.guided_route_active = True
    adapter.guided_route_id = "guided_objects"
    adapter.guided_route_total = 4
    adapter.guided_route_index = 1
    adapter.guided_current_waypoint = {"target_name": "bottle_green"}
    dispatched: list[dict[str, object]] = []
    adapter._dispatch_nav_goal = lambda goal: dispatched.append(dict(goal))

    adapter._execute(_command("stop", command_id="cmd-stop", target="system"))

    assert old_goal.cancel_calls == 1
    assert adapter.current_action_state["phase"] == "canceled"
    assert adapter.current_action_state["action"] == "patrol_route"
    assert adapter.current_action_state["can_accept_normal_command"] is True
    assert adapter.guided_route_active is False
    assert adapter.nav_queue == []
    assert adapter.motion_twist is None
    assert adapter.nav_cancel_pending is False

    adapter._execute(
        _command(
            "go_to_pose",
            command_id="cmd-next",
            parameters_json='{"x_m": 1.0, "y_m": 0.5, "yaw_deg": 0.0}',
        )
    )

    assert adapter.active_action == "go_to_pose"
    assert dispatched == [{"x_m": 1.0, "y_m": 0.5, "yaw_deg": 0.0}]


def test_new_route_waits_for_canceled_goal_terminal_before_dispatch() -> None:
    adapter = _runtime()
    old_goal = _AsyncCancelableGoal()
    adapter.active_nav_goal = old_goal
    adapter.active_nav_goal_generation = adapter.nav_generation
    adapter.active_nav_result_future = old_goal.result_future
    adapter.nav_goal_deadline = 80.0
    dispatched: list[dict[str, object]] = []
    adapter._dispatch_nav_goal = lambda goal: dispatched.append(dict(goal))

    adapter._cancel_navigation(clear_workflow=True)
    adapter.nav_route_name = "inspection"
    adapter.nav_queue = [
        {"x_m": 1.0, "y_m": 0.5, "yaw_deg": 0.0},
        {"x_m": -0.4, "y_m": 0.8, "yaw_deg": 90.0},
    ]
    adapter._send_next_goal()

    assert old_goal.cancel_calls == 1
    assert adapter.nav_cancel_pending is True
    assert adapter.deferred_nav_goal == {
        "x_m": 1.0,
        "y_m": 0.5,
        "yaw_deg": 0.0,
    }
    assert adapter.nav_queue == [{"x_m": -0.4, "y_m": 0.8, "yaw_deg": 90.0}]
    assert dispatched == []

    old_goal.result_future.finish(6)

    assert dispatched == [{"x_m": 1.0, "y_m": 0.5, "yaw_deg": 0.0}]
    assert adapter.nav_cancel_pending is False
    assert adapter.deferred_nav_goal is None
    assert adapter.nav_route_name == "inspection"
    assert adapter.nav_queue == [{"x_m": -0.4, "y_m": 0.8, "yaw_deg": 90.0}]
    assert adapter.current_action_state["phase"] != "failed"


def test_cancel_clears_workflow_and_starts_bounded_home_recovery(monkeypatch) -> None:
    now = [25.0]
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: now[0])
    adapter = _runtime()
    old_goal = _CancelableGoal()
    adapter.active_nav_goal = old_goal
    adapter.pending_task = {"action": "inspect"}
    adapter.nav_queue = [{"x_m": 2.0, "y_m": 1.0}]
    adapter.guided_route_active = True
    adapter.guided_route_id = "guided_objects"
    dispatched: list[dict[str, object]] = []
    adapter._dispatch_nav_goal = lambda goal: dispatched.append(dict(goal))

    adapter._execute(_command("cancel", command_id="cmd-cancel", target="system"))

    assert old_goal.cancel_calls == 1
    assert adapter.pending_task is None
    assert adapter.nav_queue == []
    assert adapter.guided_route_active is False
    assert adapter.nav_cancel_pending is False
    assert adapter.recovery_active is True
    assert adapter.recovery_action == "cancel"
    assert (
        adapter.recovery_deadline == now[0] + sim_adapter.FORCED_HOME_RECOVERY_TIMEOUT_S
    )
    assert dispatched
    assert adapter.current_action_state["phase"] == "preempting"
    assert {"stop", "report_status", "return_home"} <= set(
        adapter.current_action_state["allowed_priority_commands"]
    )


def test_emergency_abort_preempts_then_completes_safe_recovery(monkeypatch) -> None:
    now = [30.0]
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: now[0])
    adapter = _runtime()
    old_goal = _CancelableGoal()
    adapter.active_nav_goal = old_goal
    adapter.nav_goal_deadline = 90.0
    dispatched: list[dict[str, object]] = []
    adapter._dispatch_nav_goal = lambda goal: dispatched.append(dict(goal))

    adapter._execute(
        _command(
            "emergency_abort_to_safe_zone",
            command_id="cmd-abort",
            target="system",
        )
    )

    assert old_goal.cancel_calls == 1
    assert adapter.recovery_active is True
    assert adapter.recovery_action == "emergency_abort_to_safe_zone"
    assert adapter.deferred_nav_goal is None
    assert adapter.current_action_state["phase"] == "preempting"
    assert dispatched

    adapter.active_nav_goal = _CancelableGoal()
    generation = adapter.nav_generation
    result_future = SimpleNamespace(
        result=lambda: SimpleNamespace(status=4),
    )
    adapter._goal_result_callback(result_future, generation)

    assert adapter.recovery_active is False
    assert adapter.current_action_state["phase"] == "completed"
    assert adapter.current_action_state["action"] == "emergency_abort_to_safe_zone"
    assert adapter.current_action_state["can_accept_normal_command"] is True


def test_guided_continue_requested_during_interaction_advances_after_contact(
    monkeypatch,
) -> None:
    adapter = _runtime()
    adapter.guided_route_active = True
    adapter.guided_route_id = "guided_objects"
    adapter.guided_route_total = 2
    adapter.guided_route_index = 0
    adapter.guided_current_waypoint = {"target_name": "ball_orange"}
    adapter.nav_queue = [{"target_name": "bottle_green", "x_m": 1.2, "y_m": 0.4}]
    adapter.object_runtime = {
        "ball_orange": {
            "x_m": 0.40,
            "y_m": 0.0,
            "z_offset_m": 0.0,
            "held": False,
            "interaction_state": "pushing",
        }
    }
    adapter.interaction_animation = {
        "action": "push_object",
        "object_key": "ball_orange",
        "generation": 1,
        "started_at": 0.0,
        "start_x_m": 0.40,
        "start_y_m": 0.0,
        "push_dx_m": 0.20,
        "push_dy_m": 0.0,
        "requires_verified_contact": False,
        "requires_gazebo_effect": False,
        "gazebo_effect_confirmed": True,
    }
    adapter.gazebo_entity_updates = {"last_success": True}
    adapter._publish_orbital_perception = lambda: {"detections": []}
    dispatched: list[dict[str, object]] = []
    adapter._send_nav_goal = lambda goal: dispatched.append(dict(goal))
    frame = SimpleNamespace(
        phase="complete",
        progress=1.0,
        arm_pose="ready",
        gripper="open",
        object_translation_progress=1.0,
        object_lift_m=0.0,
        object_release_progress=0.0,
        button_depression_m=0.0,
        complete=True,
    )
    monkeypatch.setattr(
        sim_adapter,
        "simulation_interaction_frame",
        lambda _action, _elapsed: frame,
    )

    adapter._continue_guided_route()
    assert adapter.guided_continue_pending is True
    assert adapter.current_action_state["phase"] == "interacting"

    adapter._tick_interaction_animation()

    assert adapter.guided_continue_pending is False
    assert adapter.interaction_animation is None
    assert adapter.guided_route_index == 1
    assert dispatched == [{"target_name": "bottle_green", "x_m": 1.2, "y_m": 0.4}]


def test_exploration_without_reached_work_fails_and_releases_runtime() -> None:
    adapter = _runtime()
    adapter.active_action = "explore_environment"
    adapter.nav_route_name = "exploration"
    adapter.status["exploration_visited_targets"] = []
    adapter._publish_orbital_perception = lambda: {
        "updated_at": "2026-07-24T10:01:00+00:00",
        "detections": [{"object_id": "ball_orange"}],
    }

    adapter._send_next_goal()

    assert adapter.current_action_state["phase"] == "failed"
    assert adapter.current_action_state["nav2_status"] == "no_observable_progress"
    assert adapter.current_action_state["can_accept_normal_command"] is True
    assert adapter.status["exploration_evidence"]["completed"] is False
    assert adapter.nav_route_name is None
    assert adapter.nav_queue == []


def test_push_without_effect_space_fails_cleanly_then_status_is_available() -> None:
    adapter = _runtime()
    max_x = float(sim_adapter.GEOFENCE_BOUNDS["max_x"])
    adapter.current_pose = (max_x - 0.65, 0.0)
    adapter.object_runtime = {
        "ball_orange": {
            "x_m": max_x - 0.25,
            "y_m": 0.0,
            "z_offset_m": 0.0,
            "held": False,
            "interaction_state": "available",
        }
    }
    adapter.visible_interactable_objects = {
        "ball_orange": {
            "label": "Pelota naranja",
            "object_class": "ball",
            "color_name": "orange",
            "x_m": max_x - 0.25,
            "y_m": 0.0,
            "collision": (0.20, 0.20, 0.20),
        }
    }
    adapter.active_action = "push_object"
    parameters = {
        "target_name": "ball_orange",
        "object_class": "ball",
        "color": "orange",
    }

    adapter._apply_object_interaction("push_object", parameters)

    assert adapter.current_action_state["phase"] == "failed"
    assert adapter.interaction_animation is None
    assert adapter.object_runtime["ball_orange"]["x_m"] == max_x - 0.25
    assert adapter.status["interaction_space"]["verified"] is False

    adapter._execute(
        _command("report_status", command_id="cmd-after-push", target="system")
    )
    assert adapter.current_action_state["phase"] == "failed"
    assert adapter.active_action == "push_object"
    status_event = adapter.action_state_pub.messages[-1].data
    assert '"action": "report_status"' in status_event
    assert '"phase": "completed"' in status_event


def test_late_navigation_and_execution_results_cannot_mutate_active_order() -> None:
    adapter = _runtime()
    adapter.nav_generation = 20
    adapter.active_nav_goal = object()
    adapter.nav_goal_deadline = 88.0
    adapter.current_action_state = {
        "phase": "navigating",
        "action": "go_to_pose",
        "message": "Orden nueva.",
    }

    adapter._goal_result_callback(
        SimpleNamespace(result=lambda: SimpleNamespace(status=6)),
        generation=19,
    )
    adapter._handle_result(
        SimpleNamespace(
            command_id="",
            executed=False,
            reason="Resultado antiguo sin correlacion.",
        )
    )

    assert adapter.active_nav_goal is not None
    assert adapter.nav_goal_deadline == 88.0
    assert adapter.current_action_state == {
        "phase": "navigating",
        "action": "go_to_pose",
        "message": "Orden nueva.",
    }
    assert adapter.pending_execution_result is None


def test_guided_route_can_continue_cancel_and_restart() -> None:
    adapter = _runtime()
    adapter.routes = {
        "guided_objects": [
            {
                "target_name": "ball_orange",
                "x_m": 0.8,
                "y_m": 0.0,
                "guided_prompt": "Pelota localizada.",
            },
            {
                "target_name": "bottle_green",
                "x_m": 1.4,
                "y_m": 0.4,
                "guided_prompt": "Botella localizada.",
            },
        ]
    }
    adapter.visible_interactable_objects = {
        "ball_orange": {"object_class": "ball"},
        "bottle_green": {"object_class": "bottle"},
    }
    adapter.visible_stations = {}
    sent: list[dict[str, object]] = []
    adapter._send_nav_goal = lambda goal: sent.append(dict(goal))

    adapter._start_guided_route("guided_objects")
    assert adapter.guided_route_active is True
    assert adapter.guided_route_index == 0
    assert sent[-1]["target_name"] == "ball_orange"

    adapter._continue_guided_route()
    assert adapter.guided_route_index == 1
    assert sent[-1]["target_name"] == "bottle_green"

    adapter._execute(_command("stop", command_id="guided-stop", target="system"))
    assert adapter.guided_route_active is False
    assert adapter.nav_queue == []

    adapter._start_guided_route("guided_objects")
    assert adapter.guided_route_active is True
    assert adapter.guided_route_index == 0
    assert sent[-1]["target_name"] == "ball_orange"


def test_release_persists_runtime_pose_and_clears_held_state(monkeypatch) -> None:
    adapter = _runtime()
    adapter.visible_interactable_objects = {
        "bottle_green": {
            "label": "Botella verde",
            "object_class": "bottle",
            "color_name": "green",
            "x_m": -1.0,
            "y_m": 0.2,
            "yaw_deg": 0.0,
            "collision": (0.08, 0.08, 0.28),
        }
    }
    adapter.object_runtime = {
        "bottle_green": {
            "x_m": 1.35,
            "y_m": -0.45,
            "z_offset_m": 0.48,
            "yaw_deg": 25.0,
            "held": True,
            "interaction_state": "held",
        }
    }
    adapter.arm_state.update(
        {"pose": "carry", "gripper": "closed", "held_object": "bottle_green"}
    )
    adapter._execute(
        _command("leave_object", command_id="leave-1", target="bottle_green")
    )
    assert adapter.interaction_animation is not None
    adapter.interaction_animation["gazebo_effect_confirmed"] = True
    frame = SimpleNamespace(
        phase="complete",
        progress=1.0,
        arm_pose="ready",
        gripper="open",
        object_translation_progress=0.0,
        object_lift_m=0.0,
        object_release_progress=1.0,
        button_depression_m=0.0,
        complete=True,
    )
    monkeypatch.setattr(
        sim_adapter,
        "simulation_interaction_frame",
        lambda _action, _elapsed: frame,
    )

    adapter._tick_interaction_animation()

    released = adapter.object_runtime["bottle_green"]
    assert released["held"] is False
    assert released["interaction_state"] == "available"
    assert released["x_m"] == 1.35
    assert released["y_m"] == -0.45
    assert released["z_offset_m"] == 0.0
    assert adapter.arm_state["held_object"] is None
    assert adapter.current_action_state["phase"] == "completed"
    assert adapter.current_action_state["action"] == "leave_object"


def test_grasp_fails_before_nav_when_every_approach_pose_is_occupied() -> None:
    adapter = _runtime()
    adapter.current_pose = (0.0, 0.0)
    adapter.visible_interactable_objects = {
        "bottle_green": {
            "label": "Botella verde",
            "object_class": "bottle",
            "color_name": "green",
            "x_m": 1.0,
            "y_m": 0.0,
            "yaw_deg": 0.0,
            "collision": (0.08, 0.08, 0.28),
        }
    }
    adapter.object_runtime = {
        "bottle_green": {
            "x_m": 1.0,
            "y_m": 0.0,
            "held": False,
            "interaction_state": "available",
        }
    }
    adapter.visible_semantic_obstacles = [
        {"x_m": 1.0, "y_m": 0.0, "sx": 3.0, "sy": 3.0}
    ]
    dispatched: list[dict[str, object]] = []
    adapter._send_nav_goal = lambda goal: dispatched.append(dict(goal))

    adapter._start_object_interaction(
        "grasp_object",
        {
            "target_name": "bottle_green",
            "object_class": "bottle",
            "color": "green",
        },
    )

    assert dispatched == []
    assert adapter.pending_task is None
    assert adapter.interaction_approach is None
    assert adapter.current_action_state["phase"] == "blocked"


def test_discovery_receives_runtime_override_and_current_scan_origin(
    monkeypatch,
) -> None:
    adapter = _runtime()
    adapter.current_pose = (0.5, -0.25)
    adapter.current_yaw = math.pi / 2.0
    adapter.visible_interactable_objects = {
        "bottle_green": {
            "label": "Botella verde",
            "object_class": "bottle",
            "color_name": "green",
            "x_m": -1.0,
            "y_m": 0.2,
            "yaw_deg": 0.0,
            "collision": (0.08, 0.08, 0.28),
        }
    }
    adapter.object_runtime = {
        "bottle_green": {
            "x_m": 1.35,
            "y_m": -0.45,
            "yaw_deg": 25.0,
            "held": False,
            "interaction_state": "available",
            "pose_revision": 8,
        }
    }
    adapter.discovery_pub = _Publisher()
    adapter._next_discovery_inventory_revision = lambda: "revision-8"
    captured: dict[str, object] = {}

    def inventory(_scenario: str, **kwargs: object) -> dict[str, object]:
        captured.update(kwargs)
        return {
            "scan_origin": {
                "x_m": kwargs["robot_x_m"],
                "y_m": kwargs["robot_y_m"],
                "yaw_deg": kwargs["robot_yaw_deg"],
            },
            "detections": [
                {
                    "object_id": "bottle_green",
                    "object_class": "bottle",
                    "color": "green",
                }
            ],
        }

    monkeypatch.setattr(
        sim_adapter,
        "discovery_inventory_for_scenario",
        inventory,
    )

    published = adapter._publish_discovery_inventory()

    override = captured["entity_overrides"]["bottle_green"]
    assert override["x_m"] == 1.35
    assert override["y_m"] == -0.45
    assert override["pose_revision"] == 8
    assert captured["robot_x_m"] == 0.5
    assert captured["robot_y_m"] == -0.25
    assert captured["robot_yaw_deg"] == 90.0
    detection = published["detections"][0]
    assert detection["x_m"] == 1.35
    assert detection["y_m"] == -0.45


def test_button_moves_only_along_its_normal_and_returns_to_origin() -> None:
    depth = 0.031
    item = {"yaw_deg": 90.0}
    offset_x, offset_y = sim_adapter.TurtleBotHriAdapter._button_press_offset(
        item, depth
    )
    normal_x = -math.sin(math.pi / 2.0)
    normal_y = math.cos(math.pi / 2.0)
    tangent_x, tangent_y = -normal_y, normal_x

    assert math.isclose(math.hypot(offset_x, offset_y), depth, abs_tol=1e-9)
    assert math.isclose(
        offset_x * tangent_x + offset_y * tangent_y,
        0.0,
        abs_tol=1e-9,
    )
    assert offset_x * normal_x + offset_y * normal_y < 0.0
    assert sim_adapter.TurtleBotHriAdapter._button_press_offset(item, 0.0) == (
        0.0,
        0.0,
    )


def test_push_rejects_obstacle_behind_ball_without_moving_it() -> None:
    adapter = _runtime()
    adapter.current_pose = (0.0, 0.0)
    adapter.object_runtime = {
        "ball_orange": {
            "x_m": 0.40,
            "y_m": 0.0,
            "z_offset_m": 0.0,
            "held": False,
            "interaction_state": "available",
        }
    }
    adapter.visible_interactable_objects = {
        "ball_orange": {
            "label": "Pelota naranja",
            "object_class": "ball",
            "color_name": "orange",
            "x_m": 0.40,
            "y_m": 0.0,
            "collision": (0.20, 0.20, 0.20),
        }
    }
    adapter.visible_semantic_obstacles = [
        {"x_m": 0.68, "y_m": 0.0, "sx": 0.20, "sy": 0.20}
    ]

    adapter._apply_object_interaction(
        "push_object",
        {
            "target_name": "ball_orange",
            "object_class": "ball",
            "color": "orange",
        },
    )

    assert adapter.interaction_animation is None
    assert adapter.object_runtime["ball_orange"]["x_m"] == 0.40
    assert adapter.object_runtime["ball_orange"]["y_m"] == 0.0
    assert adapter.status["interaction_space"]["reason"] == "push_corridor_blocked"
    assert adapter.current_action_state["phase"] == "failed"
