from __future__ import annotations

from dataclasses import dataclass


INTERACTION_DURATIONS_S: dict[str, float] = {
    "push_object": 3.2,
    "grasp_object": 3.8,
    "press_button": 2.8,
    "release_object": 2.0,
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
