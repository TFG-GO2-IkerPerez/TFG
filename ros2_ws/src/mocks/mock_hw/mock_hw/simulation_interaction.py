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
INTERACTION_NAV_STAND_OFF_M: dict[str, float] = {
    # Leave a short visible final approach without asking Nav2 to finish inside
    # the object's inflated footprint. Each value follows its contact envelope.
    "push_object": 0.60,
    "grasp_object": 0.67,
    "press_button": 0.80,
}
OBJECT_APPROACH_RETRY_OFFSETS_DEG = (60.0, -60.0, 120.0, -120.0, 180.0)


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


def interaction_navigation_stand_off_m(action: str) -> float:
    try:
        return INTERACTION_NAV_STAND_OFF_M[action]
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

    fallback = {
        "x_m": float(fallback_goal["x_m"]),
        "y_m": float(fallback_goal["y_m"]),
        "yaw_deg": fallback_yaw_deg,
    }
    dynamic_clearance = _approach_goal_clearance_m(
        dynamic_goal, obstacle_footprints, escape_goal
    )
    fallback_clearance = _approach_goal_clearance_m(
        fallback, obstacle_footprints, escape_goal
    )
    if (
        dynamic_clearance < min_neighbor_clearance_m
        and fallback_clearance > dynamic_clearance
    ):
        return fallback
    return dynamic_goal


def _approach_goal_clearance_m(
    goal: dict[str, float],
    obstacle_footprints: tuple[tuple[float, float, float], ...],
    escape_goal: tuple[float, float] | None,
) -> float:
    if not obstacle_footprints:
        return math.inf
    goal_x = float(goal["x_m"])
    goal_y = float(goal["y_m"])
    point_clearance = min(
        math.hypot(goal_x - obstacle_x, goal_y - obstacle_y) - obstacle_radius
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
                (obstacle_x - goal_x) * segment_dx + (obstacle_y - goal_y) * segment_dy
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


def object_approach_candidates(
    robot_pose: tuple[float, float],
    object_pose: tuple[float, float],
    *,
    fallback_goal: dict[str, float] | None,
    obstacle_footprints: tuple[tuple[float, float, float], ...] = (),
    escape_goal: tuple[float, float] | None = None,
    stand_off_m: float = OBJECT_NAV_STAND_OFF_M,
    min_neighbor_clearance_m: float = OBJECT_NAV_MIN_NEIGHBOR_CLEARANCE_M,
    max_candidates: int = 4,
    prefer_fallback: bool = False,
) -> tuple[dict[str, float], ...]:
    """Return ordered, distinct Nav2 goals with clear retry and escape corridors."""

    if max_candidates < 1:
        raise ValueError("max_candidates must be positive")
    preferred = select_object_approach_goal(
        robot_pose,
        object_pose,
        fallback_goal=fallback_goal,
        obstacle_footprints=obstacle_footprints,
        escape_goal=escape_goal,
        stand_off_m=stand_off_m,
        min_neighbor_clearance_m=min_neighbor_clearance_m,
    )
    object_x, object_y = (float(value) for value in object_pose)

    def project_to_stand_off(goal: dict[str, float]) -> dict[str, float]:
        side_dx = float(goal["x_m"]) - object_x
        side_dy = float(goal["y_m"]) - object_y
        side_distance = math.hypot(side_dx, side_dy)
        if side_distance <= 1e-6:
            return dict(goal)
        goal_x = object_x + side_dx / side_distance * stand_off_m
        goal_y = object_y + side_dy / side_distance * stand_off_m
        return {
            "x_m": round(goal_x, 3),
            "y_m": round(goal_y, 3),
            "yaw_deg": round(
                math.degrees(math.atan2(object_y - goal_y, object_x - goal_x)),
                1,
            ),
        }

    projected_fallback = (
        project_to_stand_off(fallback_goal) if isinstance(fallback_goal, dict) else None
    )
    if isinstance(fallback_goal, dict) and (
        round(float(preferred["x_m"]), 3),
        round(float(preferred["y_m"]), 3),
    ) == (
        round(float(fallback_goal["x_m"]), 3),
        round(float(fallback_goal["y_m"]), 3),
    ):
        preferred = projected_fallback or preferred
    dynamic = object_approach_goal(
        robot_pose,
        object_pose,
        stand_off_m=stand_off_m,
        fallback_yaw_deg=float(preferred.get("yaw_deg", 0.0)),
    )
    raw_candidates = [preferred, dynamic]
    if projected_fallback is not None:
        raw_candidates.append(projected_fallback)

    robot_x, robot_y = (float(value) for value in robot_pose)
    current_side = math.atan2(robot_y - object_y, robot_x - object_x)
    for offset_deg in OBJECT_APPROACH_RETRY_OFFSETS_DEG:
        angle = current_side + math.radians(offset_deg)
        goal_x = object_x + math.cos(angle) * stand_off_m
        goal_y = object_y + math.sin(angle) * stand_off_m
        raw_candidates.append(
            {
                "x_m": round(goal_x, 3),
                "y_m": round(goal_y, 3),
                "yaw_deg": round(
                    math.degrees(math.atan2(object_y - goal_y, object_x - goal_x)),
                    1,
                ),
            }
        )

    unique: list[dict[str, float]] = []
    seen: set[tuple[float, float]] = set()
    for goal in raw_candidates:
        key = (round(float(goal["x_m"]), 3), round(float(goal["y_m"]), 3))
        if key in seen:
            continue
        seen.add(key)
        unique.append(goal)

    safe = [
        goal
        for goal in unique
        if _approach_goal_clearance_m(goal, obstacle_footprints, escape_goal)
        >= min_neighbor_clearance_m
    ]
    ranking_goal = (
        projected_fallback
        if prefer_fallback and projected_fallback is not None
        else preferred
    )
    preferred_key = (
        round(float(ranking_goal["x_m"]), 3),
        round(float(ranking_goal["y_m"]), 3),
    )
    safe.sort(
        key=lambda goal: (
            (
                0
                if (
                    round(float(goal["x_m"]), 3),
                    round(float(goal["y_m"]), 3),
                )
                == preferred_key
                else 1
            ),
            math.hypot(float(goal["x_m"]) - robot_x, float(goal["y_m"]) - robot_y),
        )
    )
    if safe:
        return tuple(safe[:max_candidates])
    # An unsafe preferred goal is not a usable fallback. Returning no
    # candidate lets the runtime fail before Nav2 or a contact animation starts.
    return ()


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


def translation_path_has_clearance(
    start_pose: tuple[float, float],
    translation: tuple[float, float],
    obstacle_footprints: tuple[tuple[float, float, float], ...],
    *,
    min_clearance_m: float = 0.10,
) -> bool:
    """Check a finite 2D effect path before moving a simulated object."""

    values = (*start_pose, *translation, min_clearance_m)
    if not all(math.isfinite(float(value)) for value in values):
        raise ValueError("translation clearance inputs must be finite")
    if min_clearance_m < 0.0:
        raise ValueError("min_clearance_m cannot be negative")

    start_x, start_y = (float(value) for value in start_pose)
    delta_x, delta_y = (float(value) for value in translation)
    length_sq = delta_x * delta_x + delta_y * delta_y
    if length_sq <= 1e-9:
        return False

    for obstacle_x, obstacle_y, obstacle_radius in obstacle_footprints:
        obstacle_values = (obstacle_x, obstacle_y, obstacle_radius)
        if not all(math.isfinite(float(value)) for value in obstacle_values):
            raise ValueError("obstacle footprints must be finite")
        if obstacle_radius < 0.0:
            raise ValueError("obstacle radius cannot be negative")
        projection = (
            (float(obstacle_x) - start_x) * delta_x
            + (float(obstacle_y) - start_y) * delta_y
        ) / length_sq
        projection = min(1.0, max(0.0, projection))
        nearest_x = start_x + projection * delta_x
        nearest_y = start_y + projection * delta_y
        clearance = math.hypot(
            nearest_x - float(obstacle_x), nearest_y - float(obstacle_y)
        ) - float(obstacle_radius)
        if clearance < min_clearance_m:
            return False
    return True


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
