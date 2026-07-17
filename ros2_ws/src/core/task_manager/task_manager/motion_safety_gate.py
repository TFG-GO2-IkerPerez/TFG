"""Compositor de las barreras de seguridad de movimiento real del Go2.

Une en UNA sola decision fail-closed todas las capas P0-P5 (freshness de odom,
obstacle interlock, salud, enlace, rate limit, geofence sobre odom, precondicion
de modo y, para navegacion, calidad de localizacion). Es la decision que toma el
nodo de laboratorio antes de dejar pasar un `Move` hacia `/cmd_vel_safe`.

Invariante: la parada (StopMove) SIEMPRE se permite; jamas depende de ninguna
barrera. Un `Move` solo pasa si TODAS las barreras configuradas lo permiten.

Las barreras son inyectables y opcionales (duck-typed): el laboratorio cablea las
que tiene. Una barrera no configurada no se evalua; es responsabilidad del que
instancia el gate cablear las criticas. Logica pura, validable offline.

Relacion con el runtime: `UnitreeRealRuntime` ya aplica routing StopMove + caps +
freshness + allowlist en el camino de envelope auditado. Este gate es la version
para el camino de streaming `/cmd_vel` real (lo consulta el nodo del bridge), y
compone ademas interlock/salud/enlace/geofence/modo, que viven fuera del runtime.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Callable


@dataclass(frozen=True)
class MotionDecision:
    allowed: bool
    reasons: tuple[str, ...] = field(default_factory=tuple)


class MotionSafetyGate:
    def __init__(
        self,
        *,
        obstacle_interlock: object | None = None,
        health_guard: object | None = None,
        link_watchdog: object | None = None,
        rate_limiter: object | None = None,
        geofence: object | None = None,
        motion_mode_gate: object | None = None,
        localization_gate: object | None = None,
        telemetry_attestation_provider: Callable[[], tuple[bool, str]] | None = None,
        require_fresh_odom: bool = False,
        odom_max_age_s: float = 0.5,
        odom_freshness_provider: Callable[[], float | None] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.obstacle_interlock = obstacle_interlock
        self.health_guard = health_guard
        self.link_watchdog = link_watchdog
        self.rate_limiter = rate_limiter
        self.geofence = geofence
        self.motion_mode_gate = motion_mode_gate
        self.localization_gate = localization_gate
        self.telemetry_attestation_provider = telemetry_attestation_provider
        self.require_fresh_odom = bool(require_fresh_odom)
        self.odom_max_age_s = float(odom_max_age_s)
        self._odom_freshness_provider = odom_freshness_provider
        self._clock = clock or time.monotonic

    def allows_stop(self) -> bool:
        """La parada nunca se bloquea."""
        return True

    def _freshness_reason(self) -> str | None:
        if not self.require_fresh_odom:
            return None
        provider = self._odom_freshness_provider
        age = provider() if provider is not None else None
        if age is None:
            return "sin odometria fresca"
        if age > self.odom_max_age_s:
            return f"odometria obsoleta ({age:.3f}s > {self.odom_max_age_s:.3f}s)"
        return None

    def _non_rate_reasons(
        self,
        *,
        forward: bool,
        x: float | None,
        y: float | None,
        dx: float,
        dy: float,
    ) -> list[str]:
        """Evalua todas las barreras salvo el rate limiter (que muta estado)."""
        reasons: list[str] = []
        if self.telemetry_attestation_provider is not None:
            telemetry_allowed, telemetry_reason = self.telemetry_attestation_provider()
            if not telemetry_allowed:
                reasons.append(telemetry_reason or "telemetria no acreditada")
        fresh = self._freshness_reason()
        if fresh is not None:
            reasons.append(fresh)
        if (
            forward
            and self.obstacle_interlock is not None
            and not self.obstacle_interlock.allows_forward()
        ):
            reasons.append("obstacle interlock")
        if self.health_guard is not None and not self.health_guard.allows_motion():
            reasons.append("salud del robot")
        if self.link_watchdog is not None and not self.link_watchdog.allows_motion():
            reasons.append("enlace")
        if (
            self.geofence is not None
            and x is not None
            and y is not None
            and not self.geofence.allows_move(x, y, dx, dy)
        ):
            reasons.append("geofence")
        if (
            self.motion_mode_gate is not None
            and not self.motion_mode_gate.allows_motion()
        ):
            reasons.append("modo de movimiento")
        return reasons

    def allows_move(
        self,
        *,
        forward: bool = True,
        x: float | None = None,
        y: float | None = None,
        dx: float = 0.0,
        dy: float = 0.0,
        kind: str = "Move",
        now: float | None = None,
    ) -> MotionDecision:
        """Decision (y commit) de un intento de Move. La parada usa allows_stop."""
        reasons = self._non_rate_reasons(forward=forward, x=x, y=y, dx=dx, dy=dy)
        if reasons:
            # No tocar el rate limiter si ya hay un bloqueo: no se enviaria nada.
            return MotionDecision(allowed=False, reasons=tuple(reasons))
        if self.rate_limiter is not None:
            ts = self._clock() if now is None else now
            if not self.rate_limiter.allow(kind, ts):
                return MotionDecision(allowed=False, reasons=("rate limit",))
        return MotionDecision(allowed=True, reasons=())

    def allows_navigation(self) -> MotionDecision:
        """Navegacion mapeada: ademas de mover, exige calidad de localizacion."""
        reasons = self._non_rate_reasons(forward=True, x=None, y=None, dx=0.0, dy=0.0)
        if (
            self.localization_gate is not None
            and not self.localization_gate.allows_navigation()
        ):
            reasons.append("calidad de localizacion")
        return MotionDecision(allowed=not reasons, reasons=tuple(reasons))

    def status(self) -> dict[str, object]:
        return {
            "barriers": {
                "freshness": self.require_fresh_odom,
                "obstacle_interlock": self.obstacle_interlock is not None,
                "health_guard": self.health_guard is not None,
                "link_watchdog": self.link_watchdog is not None,
                "rate_limiter": self.rate_limiter is not None,
                "geofence": self.geofence is not None,
                "motion_mode_gate": self.motion_mode_gate is not None,
                "localization_gate": self.localization_gate is not None,
                "telemetry_attestation": self.telemetry_attestation_provider
                is not None,
            },
            "stop_always_allowed": True,
        }


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_flag(name: str) -> bool:
    return os.getenv(name, "0").strip().lower() in {"1", "true", "yes", "on"}


def build_motion_safety_gate(
    *,
    odom_freshness_provider: Callable[[], float | None] | None = None,
    clock: Callable[[], float] | None = None,
    telemetry_attestation_provider: Callable[[], tuple[bool, str]] | None = None,
) -> MotionSafetyGate:
    """Construye un MotionSafetyGate con TODAS las barreras cableadas desde env.

    Una sola llamada para el nodo de laboratorio; los umbrales se pueden ajustar
    por entorno sin tocar codigo (defaults conservadores). Las barreras se crean
    "vacias": el nodo las alimenta con datos de sensores en cada ciclo (update()).

    Umbrales (env / default):
      TFG_GO2_OBSTACLE_STOP_M (0.40), TFG_GO2_OBSTACLE_CLEAR_M (0.60),
      TFG_GO2_BATTERY_MIN (0.15), TFG_GO2_BATTERY_WARN (0.25),
      TFG_GO2_MOTOR_TEMP_MAX (80), TFG_GO2_MOTOR_TEMP_WARN (70),
      TFG_GO2_LINK_DEGRADED_S (0.5), TFG_GO2_LINK_LOST_S (1.0),
      TFG_GO2_CMD_MIN_INTERVAL_S (0.1), TFG_GO2_GEOFENCE_HALF_M (1.5),
      TFG_GO2_REQUIRED_MODE (ai), TFG_GO2_LOC_MIN_QUALITY (0.6),
      TFG_GO2_REQUIRE_FRESH_ODOM (0), TFG_GO2_ODOM_MAX_AGE_S (0.5).
    """
    from task_manager.command_rate_limiter import CommandRateLimiter
    from task_manager.link_watchdog import LinkWatchdog
    from task_manager.localization_quality_gate import LocalizationQualityGate
    from task_manager.motion_mode_gate import MotionModeGate
    from task_manager.obstacle_interlock import ObstacleInterlock
    from task_manager.odom_geofence import OdomGeofence
    from task_manager.robot_health_guard import RobotHealthGuard

    return MotionSafetyGate(
        obstacle_interlock=ObstacleInterlock(
            stop_distance_m=_env_float("TFG_GO2_OBSTACLE_STOP_M", 0.40),
            clear_distance_m=_env_float("TFG_GO2_OBSTACLE_CLEAR_M", 0.60),
        ),
        health_guard=RobotHealthGuard(
            min_battery_soc=_env_float("TFG_GO2_BATTERY_MIN", 0.15),
            warn_battery_soc=_env_float("TFG_GO2_BATTERY_WARN", 0.25),
            max_motor_temp_c=_env_float("TFG_GO2_MOTOR_TEMP_MAX", 80.0),
            warn_motor_temp_c=_env_float("TFG_GO2_MOTOR_TEMP_WARN", 70.0),
        ),
        link_watchdog=LinkWatchdog(
            degraded_after_s=_env_float("TFG_GO2_LINK_DEGRADED_S", 0.5),
            lost_after_s=_env_float("TFG_GO2_LINK_LOST_S", 1.0),
            clock=clock,
        ),
        rate_limiter=CommandRateLimiter(
            min_interval_s=_env_float("TFG_GO2_CMD_MIN_INTERVAL_S", 0.1),
            clock=clock,
        ),
        geofence=OdomGeofence.square(_env_float("TFG_GO2_GEOFENCE_HALF_M", 1.5)),
        motion_mode_gate=MotionModeGate(
            required_mode=os.getenv("TFG_GO2_REQUIRED_MODE", "ai").strip() or "ai"
        ),
        localization_gate=LocalizationQualityGate(
            min_quality=_env_float("TFG_GO2_LOC_MIN_QUALITY", 0.6)
        ),
        telemetry_attestation_provider=telemetry_attestation_provider,
        require_fresh_odom=_env_flag("TFG_GO2_REQUIRE_FRESH_ODOM"),
        odom_max_age_s=_env_float("TFG_GO2_ODOM_MAX_AGE_S", 0.5),
        odom_freshness_provider=odom_freshness_provider,
        clock=clock,
    )
