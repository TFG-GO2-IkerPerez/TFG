from __future__ import annotations

import math
from dataclasses import dataclass


INTERACTION_DURATIONS_S: dict[str, float] = {
    "push_object": 3.2,
    "grasp_object": 3.8,
    "press_button": 2.8,
    "release_object": 2.0,
}

# Nav2 stops before the inflated object footprint. The adapter then performs a
# short, slow final approach that is exclusive to simulation. Distances are
# measured from the mobile-base center to the object center.
OBJECT_NAV_STAND_OFF_M = 0.72
OBJECT_NAV_MIN_NEIGHBOR_CLEARANCE_M = 0.50
INTERACTION_REACH_TOLERANCE_M = 0.025
INTERACTION_REACH_M: dict[str, float] = {
    # PolygonStop reaches 0.30 m in front of the base and the simulated ball
    # radius is 0.10 m. This arm/contact envelope completes before that
    # fail-closed boundary while the base is visibly next to the object.
    "push_object": 0.42,
    "grasp_object": 0.52,
    # The simulated D1 reaches farther for a fixed wall control. Keeping the
    # base outside its stop envelope lets Nav2 turn away after the press.
    "press_button": 0.68,
}


@dataclass(frozen=True)
class SimulationInteractionFrame:
    phase: str
    progress: float
    arm_pose: str
    gripper: str
    object_translation_progress: float = 0.0
    object_lift_m: float = 0.0
    object_release_progress: float = 0.0
    button_depression_m: float = 0.0
    complete: bool = False


@dataclass(frozen=True)
class SimulationContactApproach:
    distance_m: float
    heading_error_rad: float
    linear_mps: float
    angular_radps: float
    reached: bool


def interaction_reach_m(action: str) -> float:
    try:
        return INTERACTION_REACH_M[action]
    except KeyError as exc:
        raise ValueError(f"unsupported simulation interaction: {action}") from exc


def object_approach_goal(
    robot_pose: tuple[float, float],
    object_pose: tuple[float, float],
    *,
    stand_off_m: float = OBJECT_NAV_STAND_OFF_M,
    fallback_yaw_deg: float = 0.0,
) -> dict[str, float]:
    """Build a pre-contact Nav2 goal from the robot's current side of an object."""

    if not math.isfinite(stand_off_m) or stand_off_m <= 0.0:
        raise ValueError("stand_off_m must be finite and positive")
    robot_x, robot_y = (float(value) for value in robot_pose)
    object_x, object_y = (float(value) for value in object_pose)
    if not all(
        math.isfinite(value) for value in (robot_x, robot_y, object_x, object_y)
    ):
        raise ValueError("robot and object poses must be finite")
    dx = object_x - robot_x
    dy = object_y - robot_y
    distance = math.hypot(dx, dy)
    if distance <= 1e-6:
        return {
            "x_m": round(robot_x, 3),
            "y_m": round(robot_y, 3),
            "yaw_deg": round(float(fallback_yaw_deg), 1),
        }
    travel = max(0.0, distance - stand_off_m)
    return {
        "x_m": round(robot_x + dx / distance * travel, 3),
        "y_m": round(robot_y + dy / distance * travel, 3),
        "yaw_deg": round(math.degrees(math.atan2(dy, dx)), 1),
    }


def select_object_approach_goal(
    robot_pose: tuple[float, float],
    object_pose: tuple[float, float],
    *,
    fallback_goal: dict[str, float] | None,
    obstacle_footprints: tuple[tuple[float, float, float], ...] = (),
    escape_goal: tuple[float, float] | None = None,
    stand_off_m: float = OBJECT_NAV_STAND_OFF_M,
    min_neighbor_clearance_m: float = OBJECT_NAV_MIN_NEIGHBOR_CLEARANCE_M,
) -> dict[str, float]:
    """Prefer the current-side goal unless a neighbour traps it or its exit."""

    fallback_yaw_deg = (
        float(fallback_goal.get("yaw_deg", 0.0))
        if isinstance(fallback_goal, dict)
        else 0.0
    )
    dynamic_goal = object_approach_goal(
        robot_pose,
        object_pose,
        stand_off_m=stand_off_m,
        fallback_yaw_deg=fallback_yaw_deg,
    )
    if not isinstance(fallback_goal, dict) or not obstacle_footprints:
        return dynamic_goal

    def clearance(goal: dict[str, float]) -> float:
        goal_x = float(goal["x_m"])
        goal_y = float(goal["y_m"])
        point_clearance = min(
            math.hypot(
                goal_x - obstacle_x,
                goal_y - obstacle_y,
            )
            - obstacle_radius
            for obstacle_x, obstacle_y, obstacle_radius in obstacle_footprints
        )
        if escape_goal is None:
            return point_clearance

        escape_x, escape_y = (float(value) for value in escape_goal)
        segment_dx = escape_x - goal_x
        segment_dy = escape_y - goal_y
        segment_length_sq = segment_dx * segment_dx + segment_dy * segment_dy

        def corridor_clearance(
            obstacle_x: float, obstacle_y: float, obstacle_radius: float
        ) -> float:
            if segment_length_sq <= 1e-9:
                distance = math.hypot(goal_x - obstacle_x, goal_y - obstacle_y)
            else:
                projection = (
                    (obstacle_x - goal_x) * segment_dx
                    + (obstacle_y - goal_y) * segment_dy
                ) / segment_length_sq
                projection = min(1.0, max(0.0, projection))
                nearest_x = goal_x + projection * segment_dx
                nearest_y = goal_y + projection * segment_dy
                distance = math.hypot(nearest_x - obstacle_x, nearest_y - obstacle_y)
            return distance - obstacle_radius

        return min(
            point_clearance,
            *(
                corridor_clearance(obstacle_x, obstacle_y, obstacle_radius)
                for obstacle_x, obstacle_y, obstacle_radius in obstacle_footprints
            ),
        )

    fallback = {
        "x_m": float(fallback_goal["x_m"]),
        "y_m": float(fallback_goal["y_m"]),
        "yaw_deg": fallback_yaw_deg,
    }
    dynamic_clearance = clearance(dynamic_goal)
    fallback_clearance = clearance(fallback)
    if (
        dynamic_clearance < min_neighbor_clearance_m
        and fallback_clearance > dynamic_clearance
    ):
        return fallback
    return dynamic_goal


def simulation_contact_approach(
    *,
    robot_pose: tuple[float, float],
    robot_yaw_rad: float,
    object_pose: tuple[float, float],
    reach_m: float,
    max_linear_mps: float = 0.09,
    max_angular_radps: float = 0.35,
) -> SimulationContactApproach:
    """Return a bounded velocity command for the final visible contact approach."""

    if not all(
        math.isfinite(float(value))
        for value in (*robot_pose, robot_yaw_rad, *object_pose, reach_m)
    ):
        raise ValueError("contact approach inputs must be finite")
    if reach_m <= 0.0 or max_linear_mps <= 0.0 or max_angular_radps <= 0.0:
        raise ValueError("contact approach limits must be positive")

    dx = float(object_pose[0]) - float(robot_pose[0])
    dy = float(object_pose[1]) - float(robot_pose[1])
    distance = math.hypot(dx, dy)
    desired_yaw = math.atan2(dy, dx) if distance > 1e-6 else float(robot_yaw_rad)
    heading_error = math.atan2(
        math.sin(desired_yaw - float(robot_yaw_rad)),
        math.cos(desired_yaw - float(robot_yaw_rad)),
    )
    reached = distance <= reach_m + INTERACTION_REACH_TOLERANCE_M
    if reached:
        return SimulationContactApproach(
            distance_m=distance,
            heading_error_rad=heading_error,
            linear_mps=0.0,
            angular_radps=0.0,
            reached=True,
        )

    angular = max(
        -max_angular_radps,
        min(max_angular_radps, heading_error * 1.6),
    )
    if abs(heading_error) > math.radians(18.0):
        linear = 0.0
    else:
        remaining = max(0.0, distance - reach_m)
        linear = min(max_linear_mps, max(0.035, remaining * 0.45))
        linear *= max(0.35, math.cos(heading_error))
    return SimulationContactApproach(
        distance_m=distance,
        heading_error_rad=heading_error,
        linear_mps=linear,
        angular_radps=angular,
        reached=False,
    )


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _smoothstep(value: float) -> float:
    value = _clamp01(value)
    return value * value * (3.0 - 2.0 * value)


def interaction_duration_s(action: str) -> float:
    try:
        return INTERACTION_DURATIONS_S[action]
    except KeyError as exc:
        raise ValueError(f"unsupported simulation interaction: {action}") from exc


def simulation_interaction_frame(
    action: str,
    elapsed_s: float,
) -> SimulationInteractionFrame:
    """Return a deterministic visual/kinematic frame for one simulated affordance."""

    duration = interaction_duration_s(action)
    progress = _clamp01(max(0.0, float(elapsed_s)) / duration)
    complete = progress >= 1.0

    if action == "push_object":
        if progress < 0.25:
            return SimulationInteractionFrame(
                phase="reaching",
                progress=progress,
                arm_pose="reaching",
                gripper="open",
            )
        if progress < 0.72:
            translated = _smoothstep((progress - 0.25) / 0.47)
            return SimulationInteractionFrame(
                phase="pushing",
                progress=progress,
                arm_pose="push",
                gripper="open",
                object_translation_progress=translated,
            )
        return SimulationInteractionFrame(
            phase="retracting" if not complete else "complete",
            progress=progress,
            arm_pose="ready",
            gripper="open",
            object_translation_progress=1.0,
            complete=complete,
        )

    if action == "grasp_object":
        if progress < 0.24:
            return SimulationInteractionFrame(
                phase="reaching",
                progress=progress,
                arm_pose="reaching",
                gripper="open",
            )
        if progress < 0.43:
            return SimulationInteractionFrame(
                phase="closing_gripper",
                progress=progress,
                arm_pose="grasp",
                gripper="closed",
            )
        lift_progress = _smoothstep((progress - 0.43) / 0.37)
        return SimulationInteractionFrame(
            phase=(
                "lifting"
                if progress < 0.8
                else ("holding" if not complete else "complete")
            ),
            progress=progress,
            arm_pose="carry",
            gripper="closed",
            object_lift_m=0.24 * lift_progress,
            complete=complete,
        )

    if action == "release_object":
        if progress < 0.68:
            release_progress = _smoothstep(progress / 0.68)
            return SimulationInteractionFrame(
                phase="lowering",
                progress=progress,
                arm_pose="lowering",
                gripper="closed",
                object_release_progress=release_progress,
            )
        return SimulationInteractionFrame(
            phase="opening_gripper" if not complete else "complete",
            progress=progress,
            arm_pose="ready",
            gripper="open",
            object_release_progress=1.0,
            complete=complete,
        )

    if progress < 0.32:
        return SimulationInteractionFrame(
            phase="reaching",
            progress=progress,
            arm_pose="reaching",
            gripper="open",
        )
    if progress < 0.66:
        press_progress = _smoothstep((progress - 0.32) / 0.17)
        release_progress = _smoothstep((progress - 0.49) / 0.17)
        depression = 0.038 * max(0.0, press_progress - release_progress)
        return SimulationInteractionFrame(
            phase="pressing" if progress < 0.51 else "releasing_button",
            progress=progress,
            arm_pose="press",
            gripper="open",
            button_depression_m=depression,
        )
    return SimulationInteractionFrame(
        phase="retracting" if not complete else "complete",
        progress=progress,
        arm_pose="ready",
        gripper="open",
        complete=complete,
    )
