from __future__ import annotations

import pytest

from mock_hw.simulation_interaction import (
    interaction_duration_s,
    simulation_interaction_frame,
)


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
