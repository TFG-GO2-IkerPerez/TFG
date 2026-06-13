"""Tests offline del MotionSafetyGate: compone P0-P5 en una decision fail-closed."""

from __future__ import annotations

from task_manager.command_rate_limiter import CommandRateLimiter
from task_manager.link_watchdog import LinkWatchdog
from task_manager.localization_quality_gate import LocalizationQualityGate
from task_manager.motion_mode_gate import MotionModeGate
from task_manager.motion_safety_gate import MotionSafetyGate
from task_manager.obstacle_interlock import ObstacleInterlock
from task_manager.odom_geofence import OdomGeofence
from task_manager.robot_health_guard import RobotHealthGuard


def _all_green_gate(clock):
    interlock = ObstacleInterlock(stop_distance_m=0.4, clear_distance_m=0.6)
    interlock.update(1.5)  # via libre
    health = RobotHealthGuard()
    health.update(battery_soc=0.9, motor_temp_c=40.0)
    link = LinkWatchdog(clock=clock)
    link.heartbeat()
    mode = MotionModeGate(required_mode="ai")
    mode.update("ai")
    return MotionSafetyGate(
        obstacle_interlock=interlock,
        health_guard=health,
        link_watchdog=link,
        motion_mode_gate=mode,
        geofence=OdomGeofence.square(1.5),
        rate_limiter=CommandRateLimiter(min_interval_s=0.0, clock=clock),
        clock=clock,
    )


def test_all_barriers_green_allows_move() -> None:
    t = {"v": 0.0}
    gate = _all_green_gate(lambda: t["v"])
    decision = gate.allows_move(forward=True, x=0.0, y=0.0, dx=0.1, dy=0.0)
    assert decision.allowed is True
    assert decision.reasons == ()


def test_stop_always_allowed() -> None:
    gate = MotionSafetyGate()  # sin barreras
    assert gate.allows_stop() is True


def test_obstacle_interlock_blocks_forward() -> None:
    interlock = ObstacleInterlock(stop_distance_m=0.4, clear_distance_m=0.6)
    interlock.update(0.2)  # obstaculo cerca -> latched
    gate = MotionSafetyGate(obstacle_interlock=interlock)
    decision = gate.allows_move(forward=True)
    assert decision.allowed is False
    assert "obstacle interlock" in decision.reasons


def test_health_link_and_geofence_each_block() -> None:
    health = RobotHealthGuard()
    health.update(fault=True)
    assert MotionSafetyGate(health_guard=health).allows_move().allowed is False

    link = LinkWatchdog(clock=lambda: 0.0)  # nunca heartbeat -> LOST
    assert MotionSafetyGate(link_watchdog=link).allows_move().allowed is False

    fence = OdomGeofence.square(1.5)
    gate = MotionSafetyGate(geofence=fence)
    # moverse desde el borde hacia fuera
    assert gate.allows_move(x=1.4, y=0.0, dx=0.5, dy=0.0).allowed is False


def test_freshness_blocks_move_but_not_stop() -> None:
    gate = MotionSafetyGate(
        require_fresh_odom=True,
        odom_max_age_s=0.5,
        odom_freshness_provider=lambda: None,
    )
    assert gate.allows_move().allowed is False
    assert gate.allows_stop() is True


def test_blocked_barrier_does_not_consume_rate_limiter() -> None:
    t = {"v": 0.0}
    mode = MotionModeGate(required_mode="ai")  # None -> bloquea
    limiter = CommandRateLimiter(min_interval_s=10.0, clock=lambda: t["v"])
    gate = MotionSafetyGate(
        motion_mode_gate=mode, rate_limiter=limiter, clock=lambda: t["v"]
    )

    blocked = gate.allows_move()  # bloqueado por modo; rate NO se consume
    assert blocked.allowed is False
    assert "modo de movimiento" in blocked.reasons

    mode.update("ai")  # modo OK
    first = gate.allows_move()  # primer uso real del rate -> permitido
    assert first.allowed is True

    second = gate.allows_move()  # dentro de la ventana de 10 s -> rate bloquea
    assert second.allowed is False
    assert "rate limit" in second.reasons


def test_navigation_requires_localization_quality() -> None:
    loc = LocalizationQualityGate(min_quality=0.6)
    gate = MotionSafetyGate(localization_gate=loc)
    assert gate.allows_navigation().allowed is False  # None -> bloquea
    loc.update(0.8)
    assert gate.allows_navigation().allowed is True


def test_unconfigured_gate_allows_move() -> None:
    # Compositor sin barreras: no evalua nada (responsabilidad del que lo cablea).
    gate = MotionSafetyGate()
    assert gate.allows_move().allowed is True
