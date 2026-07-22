from __future__ import annotations

from mock_hw.turtlebot_sim_adapter import (
    simulation_exploration_uses_orbital_refresh,
)


def test_complete_exploration_overrides_hardware_safe_orbital_mode() -> None:
    assert not simulation_exploration_uses_orbital_refresh(
        {"mode": "orbital_refresh", "presentation_tour": True}
    )


def test_scan_keeps_orbital_observation_when_presentation_tour_is_false() -> None:
    assert simulation_exploration_uses_orbital_refresh(
        {"mode": "orbital_refresh", "presentation_tour": False}
    )


def test_orbital_close_requires_explicit_false_presentation_flag() -> None:
    assert not simulation_exploration_uses_orbital_refresh({"mode": "orbital_refresh"})
