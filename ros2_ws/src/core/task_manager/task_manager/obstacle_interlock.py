"""Interlock de obstaculo frontal para el Go2 real (fase de laboratorio, P1).

Logica pura, sin ROS ni sensores en vivo: se alimenta con lecturas de distancia
frontal (de un LaserScan/LiDAR) via `update()`. Reglas de seguridad:

- por debajo de `stop_distance_m` el avance se bloquea y el interlock queda
  LATCHED: NO se rearma solo aunque el obstaculo desaparezca (sin auto-resume);
- rearmar exige `acknowledge_clear()` explicito (operador) y que la ultima
  lectura sea segura (>= `clear_distance_m`, con histeresis);
- el avance tambien se bloquea si no hay lectura fresca (fail-safe): no se avanza
  a ciegas;
- la parada (StopMove), el retroceso y el giro NUNCA se bloquean.

Pensado para que un nodo real lo consulte antes de dejar pasar `/cmd_vel` de
avance hacia `/cmd_vel_safe`, y para publicar el lock `obstacle_interlock_lock`
del twist_mux. Aqui solo vive la decision, validada offline.

Credito (idea reimplementada, sin copiar codigo): patron zero-velocity/interlock
de botbotrobotics/BotBrain y roy4222/PawAI.
"""

from __future__ import annotations


class ObstacleInterlock:
    def __init__(
        self,
        *,
        stop_distance_m: float = 0.40,
        clear_distance_m: float = 0.60,
    ) -> None:
        if clear_distance_m < stop_distance_m:
            raise ValueError(
                "clear_distance_m debe ser >= stop_distance_m (histeresis)."
            )
        self.stop_distance_m = float(stop_distance_m)
        self.clear_distance_m = float(clear_distance_m)
        self._latched = False
        self._last_distance_m: float | None = None

    def update(self, distance_m: float | None) -> None:
        """Registra la ultima distancia frontal. Dispara (latch) si <= stop."""
        self._last_distance_m = distance_m
        if distance_m is not None and distance_m <= self.stop_distance_m:
            self._latched = True

    @property
    def triggered(self) -> bool:
        return self._latched

    @property
    def last_distance_m(self) -> float | None:
        return self._last_distance_m

    def allows_forward(self) -> bool:
        """Avance permitido solo si: no latched, hay lectura fresca y es segura."""
        if self._latched:
            return False
        if self._last_distance_m is None:
            return False  # fail-safe: no avanzar sin dato.
        return self._last_distance_m > self.stop_distance_m

    def acknowledge_clear(self) -> bool:
        """Intento explicito de rearme. Solo si la ultima lectura es segura."""
        if self._last_distance_m is None:
            return False
        if self._last_distance_m >= self.clear_distance_m:
            self._latched = False
            return True
        return False

    def status(self) -> dict[str, object]:
        return {
            "triggered": self._latched,
            "last_distance_m": self._last_distance_m,
            "stop_distance_m": self.stop_distance_m,
            "clear_distance_m": self.clear_distance_m,
            "allows_forward": self.allows_forward(),
            "auto_resume": False,
        }
