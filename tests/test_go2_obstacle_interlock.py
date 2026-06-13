"""Tests offline del ObstacleInterlock frontal (P1): latched, sin auto-resume."""

from __future__ import annotations

import pytest

from task_manager.obstacle_interlock import ObstacleInterlock


def test_interlock_triggers_below_stop_distance() -> None:
    interlock = ObstacleInterlock(stop_distance_m=0.4, clear_distance_m=0.6)

    interlock.update(0.3)

    assert interlock.triggered is True
    assert interlock.allows_forward() is False


def test_interlock_does_not_auto_resume_when_obstacle_clears() -> None:
    interlock = ObstacleInterlock(stop_distance_m=0.4, clear_distance_m=0.6)
    interlock.update(0.3)

    interlock.update(1.0)  # obstaculo desaparece...

    assert interlock.triggered is True  # ...pero sigue latched.
    assert interlock.allows_forward() is False


def test_interlock_acknowledge_clear_only_when_safe() -> None:
    interlock = ObstacleInterlock(stop_distance_m=0.4, clear_distance_m=0.6)
    interlock.update(0.3)

    interlock.update(0.5)  # entre stop y clear: no se puede rearmar.
    assert interlock.acknowledge_clear() is False
    assert interlock.triggered is True

    interlock.update(0.8)  # por encima de clear: rearme permitido.
    assert interlock.acknowledge_clear() is True
    assert interlock.triggered is False
    assert interlock.allows_forward() is True


def test_interlock_blocks_forward_without_reading() -> None:
    interlock = ObstacleInterlock(stop_distance_m=0.4, clear_distance_m=0.6)

    interlock.update(None)

    assert interlock.allows_forward() is False  # fail-safe.


def test_interlock_rejects_bad_hysteresis() -> None:
    with pytest.raises(ValueError):
        ObstacleInterlock(stop_distance_m=0.6, clear_distance_m=0.4)


def test_interlock_status_reports_no_auto_resume() -> None:
    interlock = ObstacleInterlock()
    status = interlock.status()
    assert status["auto_resume"] is False
