"""Tests offline de las capas de estado del robot real (P4):
guard de salud, watchdog de enlace y rate limiter de comandos.
"""

from __future__ import annotations

import pytest

from task_manager.command_rate_limiter import CommandRateLimiter
from task_manager.link_watchdog import LinkState, LinkWatchdog
from task_manager.robot_health_guard import RobotHealthGuard


# --------------------------------------------------------------------------- #
# A. RobotHealthGuard                                                          #
# --------------------------------------------------------------------------- #
def test_health_blocks_on_critical_battery() -> None:
    guard = RobotHealthGuard(min_battery_soc=0.15, warn_battery_soc=0.25)
    guard.update(battery_soc=0.10)
    assert guard.triggered is True
    assert guard.allows_motion() is False


def test_health_blocks_on_overtemperature_and_fault() -> None:
    g1 = RobotHealthGuard(max_motor_temp_c=80.0)
    g1.update(motor_temp_c=85.0)
    assert g1.allows_motion() is False

    g2 = RobotHealthGuard()
    g2.update(fault=True)
    assert g2.allows_motion() is False


def test_health_warns_but_allows_between_thresholds() -> None:
    guard = RobotHealthGuard(min_battery_soc=0.15, warn_battery_soc=0.25)
    guard.update(battery_soc=0.20)
    assert guard.allows_motion() is True
    assert guard.warnings()


def test_health_no_auto_resume_until_acknowledge() -> None:
    guard = RobotHealthGuard(min_battery_soc=0.15, warn_battery_soc=0.25)
    guard.update(battery_soc=0.10)
    guard.update(battery_soc=0.90)  # bateria recuperada...
    assert guard.triggered is True  # ...pero sigue latched.
    assert guard.acknowledge_recovery() is True
    assert guard.allows_motion() is True


def test_health_acknowledge_refused_when_still_warning() -> None:
    guard = RobotHealthGuard(min_battery_soc=0.15, warn_battery_soc=0.25)
    guard.update(battery_soc=0.10)
    guard.update(battery_soc=0.20)  # aun en zona de aviso.
    assert guard.acknowledge_recovery() is False
    assert guard.triggered is True


def test_health_missing_data_does_not_block() -> None:
    guard = RobotHealthGuard()
    guard.update()  # sin lecturas.
    assert guard.allows_motion() is True


def test_health_rejects_bad_thresholds() -> None:
    with pytest.raises(ValueError):
        RobotHealthGuard(min_battery_soc=0.3, warn_battery_soc=0.1)


# --------------------------------------------------------------------------- #
# B. LinkWatchdog                                                              #
# --------------------------------------------------------------------------- #
def _clock():
    state = {"t": 0.0}
    return state, (lambda: state["t"])


def test_link_connected_after_heartbeat() -> None:
    state, clock = _clock()
    wd = LinkWatchdog(degraded_after_s=0.5, lost_after_s=1.0, clock=clock)
    wd.heartbeat()
    assert wd.state() == LinkState.CONNECTED
    assert wd.allows_motion() is True


def test_link_degrades_then_lost() -> None:
    state, clock = _clock()
    wd = LinkWatchdog(degraded_after_s=0.5, lost_after_s=1.0, clock=clock)
    wd.heartbeat()
    state["t"] = 0.6
    assert wd.state() == LinkState.DEGRADED
    state["t"] = 1.2
    assert wd.state() == LinkState.LOST
    assert wd.should_emergency_stop() is True


def test_link_no_auto_resume_until_acknowledge() -> None:
    state, clock = _clock()
    wd = LinkWatchdog(degraded_after_s=0.5, lost_after_s=1.0, clock=clock)
    wd.heartbeat()
    state["t"] = 1.5
    assert wd.state() == LinkState.LOST
    state["t"] = 1.6
    wd.heartbeat()  # el enlace vuelve...
    assert wd.state() == LinkState.LOST  # ...pero sigue latched.
    assert wd.acknowledge_reconnect() is True
    assert wd.state() == LinkState.CONNECTED


def test_link_never_heartbeat_is_lost() -> None:
    state, clock = _clock()
    wd = LinkWatchdog(clock=clock)
    assert wd.state() == LinkState.LOST


def test_link_rejects_bad_config() -> None:
    with pytest.raises(ValueError):
        LinkWatchdog(degraded_after_s=1.0, lost_after_s=0.5)


# --------------------------------------------------------------------------- #
# C. CommandRateLimiter                                                        #
# --------------------------------------------------------------------------- #
def test_rate_limiter_throttles_repeated_moves() -> None:
    state, clock = _clock()
    limiter = CommandRateLimiter(min_interval_s=0.1, clock=clock)
    assert limiter.allow("Move") is True
    state["t"] = 0.05
    assert limiter.allow("Move") is False  # demasiado pronto.
    state["t"] = 0.15
    assert limiter.allow("Move") is True


def test_rate_limiter_never_throttles_stop() -> None:
    state, clock = _clock()
    limiter = CommandRateLimiter(min_interval_s=1.0, clock=clock)
    for _ in range(10):  # rafaga de paradas, mismo instante.
        assert limiter.allow("StopMove") is True


def test_rate_limiter_per_kind_intervals() -> None:
    state, clock = _clock()
    limiter = CommandRateLimiter(min_interval_s={"Move": 0.2}, clock=clock)
    assert limiter.allow("Move") is True
    state["t"] = 0.1
    assert limiter.allow("Move") is False
    # Un tipo no listado usa el default (0.1).
    assert limiter.allow("BalanceStand") is True
