from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from mock_hw.sim_catalog import INTERACTABLE_OBJECTS
from mock_hw.simulation_interaction import (
    INTERACTION_REACH_TOLERANCE_M,
    interaction_navigation_stand_off_m,
    interaction_reach_m,
    interaction_duration_s,
    object_approach_candidates,
    object_approach_goal,
    select_object_approach_goal,
    simulation_contact_approach,
    simulation_interaction_frame,
)


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "action", ["push_object", "grasp_object", "press_button", "release_object"]
)
def test_interactions_have_observable_non_terminal_phases(action: str) -> None:
    duration = interaction_duration_s(action)

    start = simulation_interaction_frame(action, 0.0)
    middle = simulation_interaction_frame(
        action, duration * (0.75 if action == "release_object" else 0.5)
    )
    end = simulation_interaction_frame(action, duration)

    assert start.phase == ("lowering" if action == "release_object" else "reaching")
    assert start.complete is False
    assert middle.complete is False
    assert middle.phase != start.phase
    assert end.phase == "complete"
    assert end.complete is True


def test_push_moves_the_target_before_reporting_completion() -> None:
    duration = interaction_duration_s("push_object")

    contact = simulation_interaction_frame("push_object", duration * 0.3)
    pushed = simulation_interaction_frame("push_object", duration * 0.72)

    assert 0.0 < contact.object_translation_progress < 1.0
    assert pushed.object_translation_progress == pytest.approx(1.0)
    assert pushed.complete is False


def test_grasp_closes_then_lifts_and_holds() -> None:
    duration = interaction_duration_s("grasp_object")

    closing = simulation_interaction_frame("grasp_object", duration * 0.3)
    lifting = simulation_interaction_frame("grasp_object", duration * 0.65)
    held = simulation_interaction_frame("grasp_object", duration)

    assert closing.gripper == "closed"
    assert lifting.object_lift_m > 0.0
    assert held.arm_pose == "carry"
    assert held.complete is True


def test_button_visibly_depresses_and_releases() -> None:
    duration = interaction_duration_s("press_button")

    pressed = simulation_interaction_frame("press_button", duration * 0.46)
    released = simulation_interaction_frame("press_button", duration * 0.7)

    assert pressed.button_depression_m > 0.0
    assert released.button_depression_m == 0.0


def test_release_lowers_object_before_opening_gripper() -> None:
    duration = interaction_duration_s("release_object")

    lowering = simulation_interaction_frame("release_object", duration * 0.4)
    opening = simulation_interaction_frame("release_object", duration * 0.8)
    released = simulation_interaction_frame("release_object", duration)

    assert 0.0 < lowering.object_release_progress < 1.0
    assert lowering.gripper == "closed"
    assert opening.object_release_progress == pytest.approx(1.0)
    assert opening.gripper == "open"
    assert released.complete is True


def test_unknown_interaction_is_rejected() -> None:
    with pytest.raises(ValueError, match="unsupported simulation interaction"):
        simulation_interaction_frame("teleport_object", 0.0)


def test_object_approach_goal_is_recomputed_from_the_current_robot_side() -> None:
    goal = object_approach_goal((1.0, 1.0), (3.0, 1.0), stand_off_m=0.72)

    assert goal == pytest.approx({"x_m": 2.28, "y_m": 1.0, "yaw_deg": 0.0})
    assert object_approach_goal(
        (4.0, 1.0), (3.0, 1.0), stand_off_m=0.72
    ) == pytest.approx({"x_m": 3.72, "y_m": 1.0, "yaw_deg": 180.0})


def test_object_approach_uses_tuned_goal_when_neighbour_traps_dynamic_side() -> None:
    button = INTERACTABLE_OBJECTS["button_red"]
    robot_pose = (-2.04, 2.17)
    object_pose = (float(button["x_m"]), float(button["y_m"]))
    dynamic_goal = object_approach_goal(robot_pose, object_pose, stand_off_m=0.72)

    goal = select_object_approach_goal(
        robot_pose,
        object_pose,
        fallback_goal=button["approach_goal"],
        obstacle_footprints=(
            (float(dynamic_goal["x_m"]), float(dynamic_goal["y_m"]), 0.20),
        ),
    )

    assert goal == pytest.approx(button["approach_goal"])


def test_object_approach_keeps_current_side_when_neighbour_clearance_is_safe() -> None:
    ball = INTERACTABLE_OBJECTS["ball_orange"]
    bottle = INTERACTABLE_OBJECTS["bottle_green"]
    bottle_radius = max(float(value) for value in bottle["collision"][:2]) / 2.0
    robot_pose = (-2.0, -0.5)
    object_pose = (float(ball["x_m"]), float(ball["y_m"]))

    goal = select_object_approach_goal(
        robot_pose,
        object_pose,
        fallback_goal=ball["approach_goal"],
        obstacle_footprints=(
            (float(bottle["x_m"]), float(bottle["y_m"]), bottle_radius),
        ),
    )

    assert goal == pytest.approx(
        object_approach_goal(robot_pose, object_pose, stand_off_m=0.72)
    )


def test_object_approach_keeps_a_clear_return_corridor_to_safe_zone() -> None:
    ball = INTERACTABLE_OBJECTS["ball_orange"]
    robot_pose = (-2.0, -0.5)
    object_pose = (float(ball["x_m"]), float(ball["y_m"]))
    dynamic_goal = object_approach_goal(robot_pose, object_pose, stand_off_m=0.72)

    goal = select_object_approach_goal(
        robot_pose,
        object_pose,
        fallback_goal=ball["approach_goal"],
        obstacle_footprints=(
            (float(dynamic_goal["x_m"]), float(dynamic_goal["y_m"]), 0.20),
        ),
        escape_goal=robot_pose,
    )

    assert goal == pytest.approx(ball["approach_goal"])


@pytest.mark.parametrize("action", ["push_object", "grasp_object", "press_button"])
def test_interaction_standoff_requires_a_visible_final_approach(action: str) -> None:
    final_approach_m = interaction_navigation_stand_off_m(action) - interaction_reach_m(
        action
    )

    assert final_approach_m > INTERACTION_REACH_TOLERANCE_M
    assert 0.10 <= final_approach_m <= 0.18


def test_object_approach_candidates_route_around_a_blocked_current_side() -> None:
    stand_off_m = interaction_navigation_stand_off_m("push_object")
    blocked_goal = object_approach_goal(
        (-2.0, 0.0), (0.0, 0.0), stand_off_m=stand_off_m
    )
    obstacle = (
        float(blocked_goal["x_m"]),
        float(blocked_goal["y_m"]),
        0.20,
    )

    candidates = object_approach_candidates(
        (-2.0, 0.0),
        (0.0, 0.0),
        fallback_goal=None,
        obstacle_footprints=(obstacle,),
        stand_off_m=stand_off_m,
        min_neighbor_clearance_m=0.25,
    )

    assert len(candidates) >= 2
    assert candidates[0] != pytest.approx(blocked_goal)
    for goal in candidates:
        clearance_m = (
            (float(goal["x_m"]) - obstacle[0]) ** 2
            + (float(goal["y_m"]) - obstacle[1]) ** 2
        ) ** 0.5 - obstacle[2]
        assert clearance_m >= 0.25
        assert ((float(goal["x_m"]) ** 2 + float(goal["y_m"]) ** 2) ** 0.5) == (
            pytest.approx(stand_off_m, abs=0.002)
        )


def test_tuned_object_side_is_projected_to_the_current_interaction_standoff() -> None:
    ball = INTERACTABLE_OBJECTS["ball_orange"]
    bottle = INTERACTABLE_OBJECTS["bottle_green"]
    stand_off_m = interaction_navigation_stand_off_m("push_object")
    bottle_radius = max(float(value) for value in bottle["collision"][:2]) / 2.0

    candidates = object_approach_candidates(
        (-2.0, -0.5),
        (float(ball["x_m"]), float(ball["y_m"])),
        fallback_goal=ball["approach_goal"],
        obstacle_footprints=(
            (float(bottle["x_m"]), float(bottle["y_m"]), bottle_radius),
        ),
        escape_goal=(-2.0, -0.5),
        stand_off_m=stand_off_m,
    )

    assert len(candidates) >= 2
    for goal in candidates:
        distance_m = (
            (float(goal["x_m"]) - float(ball["x_m"])) ** 2
            + (float(goal["y_m"]) - float(ball["y_m"])) ** 2
        ) ** 0.5
        assert distance_m == pytest.approx(stand_off_m, abs=0.002)


def test_observation_can_prioritize_the_projected_tuned_goal() -> None:
    bottle = INTERACTABLE_OBJECTS["bottle_green"]
    fallback = bottle["approach_goal"]

    default_candidates = object_approach_candidates(
        (-1.31, 2.09),
        (float(bottle["x_m"]), float(bottle["y_m"])),
        fallback_goal=fallback,
        escape_goal=(0.6, 0.6),
    )
    observation_candidates = object_approach_candidates(
        (-1.31, 2.09),
        (float(bottle["x_m"]), float(bottle["y_m"])),
        fallback_goal=fallback,
        escape_goal=(0.6, 0.6),
        prefer_fallback=True,
    )

    assert observation_candidates[0] != pytest.approx(default_candidates[0])
    assert observation_candidates[0] == pytest.approx(
        object_approach_goal(
            (float(fallback["x_m"]), float(fallback["y_m"])),
            (float(bottle["x_m"]), float(bottle["y_m"])),
            stand_off_m=0.72,
            fallback_yaw_deg=float(fallback["yaw_deg"]),
        )
    )


def test_contact_approach_aligns_before_advancing() -> None:
    command = simulation_contact_approach(
        robot_pose=(0.0, 0.0),
        robot_yaw_rad=1.57,
        object_pose=(0.7, 0.0),
        reach_m=interaction_reach_m("push_object"),
    )

    assert command.reached is False
    assert command.linear_mps == 0.0
    assert command.angular_radps < 0.0


def test_contact_approach_advances_slowly_and_stops_inside_reach() -> None:
    advancing = simulation_contact_approach(
        robot_pose=(0.0, 0.0),
        robot_yaw_rad=0.0,
        object_pose=(0.7, 0.0),
        reach_m=interaction_reach_m("push_object"),
    )
    reached = simulation_contact_approach(
        robot_pose=(0.34, 0.0),
        robot_yaw_rad=0.0,
        object_pose=(0.7, 0.0),
        reach_m=interaction_reach_m("push_object"),
    )

    assert 0.0 < advancing.linear_mps <= 0.09
    assert advancing.angular_radps == pytest.approx(0.0)
    assert reached.reached is True
    assert reached.linear_mps == reached.angular_radps == 0.0


def test_push_contact_envelope_finishes_before_collision_monitor_stop() -> None:
    config = yaml.safe_load(
        (ROOT / "config/nav2/collision_monitor_tfg.yaml").read_text(encoding="utf-8")
    )
    points = config["collision_monitor"]["ros__parameters"]["PolygonStop"]["points"]
    stop_front_m = max(float(value) for value in points[0::2])
    ball_diameter_m = float(INTERACTABLE_OBJECTS["ball_orange"]["collision"][0])
    completion_distance_m = (
        interaction_reach_m("push_object") + INTERACTION_REACH_TOLERANCE_M
    )
    clearance_m = completion_distance_m - stop_front_m - ball_diameter_m / 2.0

    assert 0.03 <= clearance_m <= 0.08


def test_press_arm_envelope_leaves_room_for_the_next_navigation_goal() -> None:
    config = yaml.safe_load(
        (ROOT / "config/nav2/collision_monitor_tfg.yaml").read_text(encoding="utf-8")
    )
    points = config["collision_monitor"]["ros__parameters"]["PolygonStop"]["points"]
    stop_front_m = max(float(value) for value in points[0::2])
    button_width_m = max(
        float(value) for value in INTERACTABLE_OBJECTS["button_red"]["collision"][:2]
    )
    completion_distance_m = (
        interaction_reach_m("press_button") + INTERACTION_REACH_TOLERANCE_M
    )
    clearance_m = completion_distance_m - stop_front_m - button_width_m / 2.0

    assert 0.18 <= clearance_m <= 0.28
