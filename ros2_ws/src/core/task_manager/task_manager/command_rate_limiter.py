"""Rate limiter de comandos al Go2 real (P4): backpressure del DataChannel WebRTC.

Enviar comandos a alta frecuencia satura el buffer del DataChannel WebRTC y
degrada la latencia (incluida la de la parada). Este limitador impone un intervalo
minimo por TIPO de comando. La parada (StopMove) esta EXENTA: nunca se limita
(su anti-rafaga lo gestiona el dedupe del runtime). Logica pura, reloj inyectable.

Credito (idea reimplementada, sin copiar codigo): dedupe/backpressure del
DataChannel de roy4222/PawAI.
"""

from __future__ import annotations

import time
from typing import Callable

# Tipos de comando exentos del rate limiting (la parada no se limita jamas).
_EXEMPT_KINDS = {"StopMove", "stop", "emergency"}


class CommandRateLimiter:
    def __init__(
        self,
        *,
        min_interval_s: float | dict[str, float] = 0.1,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._default_interval = (
            float(min_interval_s) if isinstance(min_interval_s, (int, float)) else 0.1
        )
        self._per_kind = (
            {str(k): float(v) for k, v in min_interval_s.items()}
            if isinstance(min_interval_s, dict)
            else {}
        )
        self._clock = clock or time.monotonic
        self._last_sent: dict[str, float] = {}

    def _interval_for(self, kind: str) -> float:
        return self._per_kind.get(kind, self._default_interval)

    def allow(self, kind: str, now: float | None = None) -> bool:
        """True si ha pasado el intervalo minimo desde el ultimo de ese tipo.

        La parada esta exenta (siempre True). Si devuelve True, marca el envio.
        """
        if kind in _EXEMPT_KINDS:
            return True
        ts = self._clock() if now is None else now
        last = self._last_sent.get(kind)
        if last is None or (ts - last) >= self._interval_for(kind):
            self._last_sent[kind] = ts
            return True
        return False

    def reset(self, kind: str | None = None) -> None:
        if kind is None:
            self._last_sent.clear()
        else:
            self._last_sent.pop(kind, None)
