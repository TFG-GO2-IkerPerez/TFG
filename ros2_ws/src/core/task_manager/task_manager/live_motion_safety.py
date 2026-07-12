"""Estado vivo que alimenta MotionSafetyGate sin acoplar su logica a ROS."""

from __future__ import annotations

import math
import time
from threading import RLock
from typing import Callable, Iterable

from .motion_safety_gate import MotionSafetyGate, build_motion_safety_gate


class LiveMotionSafetyState:
    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        odom_max_age_s: float = 0.5,
        front_cone_deg: float = 35.0,
    ) -> None:
        self._clock = clock or time.monotonic
        self._lock = RLock()
        self._last_odom_at: float | None = None
        self._pose: tuple[float, float] | None = None
        self._first_heartbeat_seen = False
        self.front_cone_rad = math.radians(front_cone_deg)
        self.gate: MotionSafetyGate = build_motion_safety_gate(
            odom_freshness_provider=self.odom_age_s,
            clock=self._clock,
        )
        # Publicar movimiento fisico nunca depende del opt-in historico de env.
        self.gate.require_fresh_odom = True
        self.gate.odom_max_age_s = float(odom_max_age_s)

    def odom_age_s(self) -> float | None:
        with self._lock:
            if self._last_odom_at is None:
                return None
            return max(0.0, self._clock() - self._last_odom_at)

    def pose(self) -> tuple[float, float] | None:
        with self._lock:
            return self._pose

    def heartbeat(self) -> None:
        with self._lock:
            watchdog = self.gate.link_watchdog
            watchdog.heartbeat()
            if not self._first_heartbeat_seen:
                # El primer dato establece la conexion inicial; no es una
                # reconexion tras perdida durante movimiento.
                watchdog.acknowledge_reconnect()
                self._first_heartbeat_seen = True

    def update_odom(self, *, x_m: float, y_m: float) -> None:
        if not (math.isfinite(x_m) and math.isfinite(y_m)):
            return
        with self._lock:
            self._pose = (float(x_m), float(y_m))
            self._last_odom_at = self._clock()
        self.heartbeat()

    def update_scan(
        self,
        ranges: Iterable[float],
        *,
        angle_min: float,
        angle_increment: float,
        range_min: float,
        range_max: float,
    ) -> float | None:
        nearest: float | None = None
        for index, raw in enumerate(ranges):
            angle = angle_min + index * angle_increment
            if abs(math.atan2(math.sin(angle), math.cos(angle))) > self.front_cone_rad:
                continue
            value = float(raw)
            if not math.isfinite(value) or value < range_min or value > range_max:
                continue
            nearest = value if nearest is None else min(nearest, value)
        self.gate.obstacle_interlock.update(nearest)
        self.heartbeat()
        return nearest

    def update_health(
        self,
        *,
        battery_soc: float | None,
        motor_temp_c: float | None,
        fault: bool,
    ) -> None:
        self.gate.health_guard.update(
            battery_soc=battery_soc,
            motor_temp_c=motor_temp_c,
            fault=fault,
        )
        self.heartbeat()

    def update_motion_mode(self, mode: str | None) -> None:
        normalized = str(mode).strip().lower() if mode is not None else None
        self.gate.motion_mode_gate.update(normalized or None)
        self.heartbeat()

    def update_localization_quality(self, quality: float | None) -> None:
        self.gate.localization_gate.update(quality)

    def acknowledge(
        self,
        *,
        link: bool = False,
        obstacle: bool = False,
        health: bool = False,
    ) -> dict[str, bool]:
        return {
            "link": bool(link and self.gate.link_watchdog.acknowledge_reconnect()),
            "obstacle": bool(
                obstacle and self.gate.obstacle_interlock.acknowledge_clear()
            ),
            "health": bool(health and self.gate.health_guard.acknowledge_recovery()),
        }

    def snapshot(self) -> dict[str, object]:
        return {
            "odom_age_s": self.odom_age_s(),
            "pose": self.pose(),
            "gate": self.gate.status(),
            "obstacle": self.gate.obstacle_interlock.status(),
            "health": self.gate.health_guard.status(),
            "link": self.gate.link_watchdog.status(),
            "motion_mode": self.gate.motion_mode_gate.status(),
            "localization": self.gate.localization_gate.status(),
        }
