"""Watchdog del enlace de control del Go2 real (P4). Logica pura, validable offline.

El control real va por WebRTC/DDS. Si el enlace se degrada o se pierde, hay que
fallar cerrado: dejar de mandar movimiento y forzar StopMove. Este watchdog
modela el estado del enlace a partir de heartbeats (p. ej. la llegada de
sportmodestate/lowstate) y un reloj inyectable:

- CONNECTED: ultimo heartbeat reciente;
- DEGRADED: sin heartbeat por mas de `degraded_after_s` (avisar, frenar suave);
- LOST: sin heartbeat por mas de `lost_after_s` -> emergencia (StopMove) y LATCH.

Una vez en LOST queda latched: no se rearma solo al volver el enlace; requiere un
heartbeat fresco Y `acknowledge_reconnect()` explicito. La parada local no depende
del enlace (ademas el bridge tiene su propio command_timeout que frena el robot).

Credito (idea reimplementada, sin copiar codigo): gestion de conexion de
abizovnuralem/go2_ros2_sdk (BSD-2) y patron de seguridad de roy4222/PawAI.
"""

from __future__ import annotations

import time
from enum import Enum
from typing import Callable


class LinkState(str, Enum):
    CONNECTED = "connected"
    DEGRADED = "degraded"
    LOST = "lost"


class LinkWatchdog:
    def __init__(
        self,
        *,
        degraded_after_s: float = 0.5,
        lost_after_s: float = 1.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if lost_after_s <= degraded_after_s:
            raise ValueError("lost_after_s debe ser > degraded_after_s.")
        self.degraded_after_s = float(degraded_after_s)
        self.lost_after_s = float(lost_after_s)
        self._clock = clock or time.monotonic
        self._last_heartbeat: float | None = None
        self._latched_lost = False

    def heartbeat(self) -> None:
        """Registra recepcion de estado del robot (enlace vivo)."""
        self._last_heartbeat = self._clock()

    def _age(self) -> float | None:
        if self._last_heartbeat is None:
            return None
        return self._clock() - self._last_heartbeat

    def state(self) -> LinkState:
        age = self._age()
        if age is None or age >= self.lost_after_s:
            self._latched_lost = True
            return LinkState.LOST
        if self._latched_lost:
            # El enlace volvio pero seguimos latched hasta acknowledge.
            return LinkState.LOST
        if age >= self.degraded_after_s:
            return LinkState.DEGRADED
        return LinkState.CONNECTED

    def should_emergency_stop(self) -> bool:
        return self.state() == LinkState.LOST

    def allows_motion(self) -> bool:
        return self.state() == LinkState.CONNECTED

    def acknowledge_reconnect(self) -> bool:
        """Rearme explicito: solo si hay un heartbeat fresco (< degraded)."""
        age = self._age()
        if age is None or age >= self.degraded_after_s:
            return False
        self._latched_lost = False
        return True

    def status(self) -> dict[str, object]:
        return {
            "state": self.state().value,
            "age_s": self._age(),
            "degraded_after_s": self.degraded_after_s,
            "lost_after_s": self.lost_after_s,
            "should_emergency_stop": self.should_emergency_stop(),
            "auto_resume": False,
        }
