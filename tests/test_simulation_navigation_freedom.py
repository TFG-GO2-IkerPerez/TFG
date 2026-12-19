"""Regression tests for chainable, physically staged simulation interactions."""

from __future__ import annotations

from types import SimpleNamespace

from mock_hw import turtlebot_sim_adapter as sim_adapter
from mock_hw.simulation_interaction import interaction_duration_s


def _state_recorder(states: list[tuple[str, str, dict[str, object]]]):
    def record(phase: str, message: str, **extra: object) -> None:
        states.append((phase, message, extra))

    return record


def test_interaction_navigation_failure_retries_a_clear_candidate() -> None:
    sent: list[dict[str, object]] = []
    states: list[tuple[str, str, dict[str, object]]] = []
    second = {"x_m": 0.4, "y_m": 0.8, "yaw_deg": -90.0}
    third = {"x_m": -0.4, "y_m": 0.8, "yaw_deg": -90.0}
    subject = SimpleNamespace(
        pending_task={
            "action": "push_object",
            "target_name": "ball_orange",
            "approach_goals": [second, third],
            "navigation_attempt": 1,
        },
        status={},
        _set_action_state=_state_recorder(states),
        _send_nav_goal=sent.append,
        _publish_status=lambda: None,
    )

    retried = sim_adapter.TurtleBotHriAdapter._retry_interaction_navigation(subject, 6)

    assert retried is True
    assert sent == [second]
    assert subject.pending_task["approach_goals"] == [third]
    assert subject.pending_task["navigation_attempt"] == 2
    assert states[-1][0] == "navigating"
    assert subject.status["interaction_navigation_retry"]["remaining_candidates"] == 1


def test_failed_contact_approach_recovers_through_remaining_navigation_goal() -> None:
    sent: list[dict[str, object]] = []
    states: list[tuple[str, str, dict[str, object]]] = []
    retry_goal = {"x_m": 0.3, "y_m": -0.7, "yaw_deg": 90.0}
    subject = SimpleNamespace(
        interaction_approach={
            "action": "push_object",
            "object_key": "ball_orange",
            "parameters": {"target_name": "ball_orange", "object_class": "ball"},
            "retry_goals": [retry_goal],
            "navigation_attempt": 1,
        },
        pending_task=None,
        status={},
        _publish_zero_twist=lambda: None,
        _set_action_state=_state_recorder(states),
        _send_nav_goal=sent.append,
        _publish_status=lambda: None,
    )
    subject._retry_interaction_navigation = lambda status: (
        sim_adapter.TurtleBotHriAdapter._retry_interaction_navigation(subject, status)
    )

    sim_adapter.TurtleBotHriAdapter._fail_interaction_approach(
        subject, "contact path blocked", "contact_approach_timeout"
    )

    assert subject.interaction_approach is None
    assert sent == [retry_goal]
    assert states[-1][0] == "navigating"
    assert all(phase != "failed" for phase, _message, _extra in states)


def test_interaction_navigation_budget_stops_all_retries(monkeypatch) -> None:
    failed_at: list[float] = []
    sent: list[dict[str, object]] = []
    subject = SimpleNamespace(
        pending_task={
            "action": "grasp_object",
            "target_name": "bottle_green",
            "approach_goals": [{"x_m": 0.4, "y_m": 0.8}],
            "navigation_attempt": 2,
            "navigation_deadline": 9.0,
        },
        _fail_interaction_navigation_budget=lambda *, now: failed_at.append(now),
        _send_nav_goal=sent.append,
    )
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: 10.0)

    handled = sim_adapter.TurtleBotHriAdapter._retry_interaction_navigation(
        subject, "timeout"
    )

    assert handled is True
    assert failed_at == [10.0]
    assert sent == []


def test_interaction_navigation_budget_failure_releases_runtime() -> None:
    class CancelableGoal:
        def __init__(self) -> None:
            self.cancel_calls = 0

        def cancel_goal_async(self) -> None:
            self.cancel_calls += 1

    goal = CancelableGoal()
    states: list[tuple[str, str, dict[str, object]]] = []
    recoveries: list[dict[str, object]] = []

    def begin_forced_home_recovery(**kwargs: object) -> bool:
        recoveries.append(dict(kwargs))
        return True

    subject = SimpleNamespace(
        pending_task={
            "action": "grasp_object",
            "target_name": "bottle_green",
        },
        active_nav_goal=goal,
        nav_generation=4,
        nav_goal_deadline=120.0,
        nav_request_pending=True,
        nav_request_generation=4,
        deferred_nav_goal={"x_m": 1.0, "y_m": 1.0},
        nav_cancel_pending=False,
        nav_cancel_deadline=0.0,
        nav_cancel_timeout_s=2.0,
        nav_queue=[{"x_m": 2.0, "y_m": 2.0}],
        interaction_approach={"active": True},
        nav_dwell_until=20.0,
        nav_dwell_time_s=2.0,
        nav_route_name="interaction",
        guided_route_active=False,
        status={},
        _request_nav_cancel=lambda active, **_kwargs: (
            active.cancel_goal_async() is None
        ),
        _publish_zero_twist=lambda: None,
        _clear_recovery=lambda: None,
        _cancel_interaction_animation=lambda: None,
        _begin_forced_home_recovery=begin_forced_home_recovery,
        _set_action_state=_state_recorder(states),
        _publish_status=lambda: None,
    )

    sim_adapter.TurtleBotHriAdapter._fail_interaction_navigation_budget(
        subject, now=50.0
    )

    assert goal.cancel_calls == 1
    assert subject.nav_generation == 5
    assert subject.nav_cancel_pending is False
    assert subject.nav_cancel_deadline == 0.0
    assert subject.pending_task is None
    assert subject.interaction_approach is None
    assert subject.active_nav_goal is None
    assert subject.deferred_nav_goal is None
    assert subject.nav_queue == []
    assert states == []
    assert recoveries == [
        {
            "failed_action": "grasp_object",
            "reason": subject.status["last_message"],
            "nav2_status": "interaction_timeout",
        }
    ]


def test_start_interaction_retains_alternate_goals_for_nav2_retry() -> None:
    sent: list[dict[str, object]] = []
    primary = {"x_m": 0.6, "y_m": 0.0, "yaw_deg": 180.0}
    alternate = {"x_m": 0.3, "y_m": 0.52, "yaw_deg": -120.0}
    subject = SimpleNamespace(
        scenario_name="lab_semantic",
        guided_route_active=False,
        status={},
        vision_state={},
        _object_navigation_goals=lambda _parameters, action: (
            "ball_orange",
            [primary, alternate],
        ),
        _set_action_state=lambda *_args, **_kwargs: None,
        _send_nav_goal=sent.append,
    )

    sim_adapter.TurtleBotHriAdapter._start_object_interaction(
        subject,
        "push_object",
        {"target_name": "ball_orange", "object_class": "ball"},
    )

    assert sent == [primary]
    assert subject.pending_task["approach_goals"] == [alternate]
    assert subject.pending_task["navigation_attempt"] == 1


def test_visible_completion_clears_workflow_for_the_next_action(monkeypatch) -> None:
    completed: list[str] = []
    duration = interaction_duration_s("press_button")
    subject = SimpleNamespace(
        interaction_animation={
            "action": "press_button",
            "object_key": "button_red",
            "started_at": 100.0,
            "start_x_m": 1.0,
            "start_y_m": 0.0,
            "last_phase": "accepted",
        },
        interaction_approach={"stale": True},
        pending_task={"stale": True},
        object_runtime={
            "button_red": {
                "x_m": 1.0,
                "y_m": 0.0,
                "z_offset_m": 0.0,
                "held": False,
                "interaction_state": "interaction_in_progress",
            }
        },
        arm_state={"pose": "ready", "gripper": "open", "held_object": None},
        vision_state={},
        status={"mode": "simulated_interaction"},
        gazebo_entity_updates={"available": True},
        button_depression_m=0.0,
        guided_route_active=False,
        guided_continue_pending=False,
        _sync_gazebo_object=lambda _key: None,
        _sync_gazebo_button_plunger=lambda _key: None,
        _publish_discovery_inventory=lambda **_kwargs: None,
        _publish_orbital_perception=lambda: None,
        _complete_action=completed.append,
        _publish_dynamic_outputs=lambda: None,
        _publish_status=lambda: None,
    )
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: 100.0 + duration + 0.01)

    sim_adapter.TurtleBotHriAdapter._tick_interaction_animation(subject)

    assert subject.interaction_animation is None
    assert subject.interaction_approach is None
    assert subject.pending_task is None
    assert subject.status["interaction_evidence"]["phase"] == "complete"
    assert subject.status["interaction_evidence"]["complete"] is True
    assert completed == ["press_button"]
