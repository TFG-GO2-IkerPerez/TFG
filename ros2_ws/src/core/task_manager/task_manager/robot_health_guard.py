"""Guard de salud del Go2 real (P4): bloquea/limita movimiento por estado del
robot (bateria, temperatura de motores, fallos). Logica pura, validable offline.

Se alimenta de un `lowstate` ya parseado (bateria %, temperatura maxima de motor,
flag de fallo). Reglas:

- bateria por debajo de `min_battery_soc`, temperatura por encima de
  `max_motor_temp_c`, o `fault` activo -> el movimiento se BLOQUEA y queda
  LATCHED (sin auto-resume): se rearma solo con `acknowledge_recovery()` y con
  lecturas ya seguras (histeresis con los umbrales de aviso);
- por debajo del umbral de aviso solo se avisa (no bloquea);
- valores ausentes (None) NO bloquean por si mismos (eso lo cubre el gate de
  freshness); este guard solo reacciona a estados KNOWN-bad.

La parada nunca depende de este guard. Pensado para que el nodo real lo consulte
antes de dejar pasar `/cmd_vel` de movimiento.

Credito (idea reimplementada, sin copiar codigo): catalogo de lowstate de
legion1581/unitree_webrtc_connect (MIT) y abizovnuralem/go2_ros2_sdk (BSD-2).
"""

from __future__ import annotations


class RobotHealthGuard:
    def __init__(
        self,
        *,
        min_battery_soc: float = 0.15,
        warn_battery_soc: float = 0.25,
        max_motor_temp_c: float = 80.0,
        warn_motor_temp_c: float = 70.0,
    ) -> None:
        if warn_battery_soc < min_battery_soc:
            raise ValueError("warn_battery_soc debe ser >= min_battery_soc.")
        if warn_motor_temp_c > max_motor_temp_c:
            raise ValueError("warn_motor_temp_c debe ser <= max_motor_temp_c.")
        self.min_battery_soc = float(min_battery_soc)
        self.warn_battery_soc = float(warn_battery_soc)
        self.max_motor_temp_c = float(max_motor_temp_c)
        self.warn_motor_temp_c = float(warn_motor_temp_c)
        self._latched = False
        self._battery_soc: float | None = None
        self._motor_temp_c: float | None = None
        self._fault = False

    def update(
        self,
        *,
        battery_soc: float | None = None,
        motor_temp_c: float | None = None,
        fault: bool = False,
    ) -> None:
        """Ingesta de un lowstate parseado. battery_soc en [0,1]; temp en C."""
        self._battery_soc = battery_soc
        self._motor_temp_c = motor_temp_c
        self._fault = bool(fault)
        if self._critical_reasons():
            self._latched = True

    def _critical_reasons(self) -> list[str]:
        reasons: list[str] = []
        if self._fault:
            reasons.append("fault activo en lowstate")
        if self._battery_soc is not None and self._battery_soc < self.min_battery_soc:
            reasons.append(
                f"bateria critica {self._battery_soc:.0%} < {self.min_battery_soc:.0%}"
            )
        if (
            self._motor_temp_c is not None
            and self._motor_temp_c > self.max_motor_temp_c
        ):
            reasons.append(
                f"temperatura critica {self._motor_temp_c:.0f}C > {self.max_motor_temp_c:.0f}C"
            )
        return reasons

    def warnings(self) -> list[str]:
        warns: list[str] = []
        if (
            self._battery_soc is not None
            and self.min_battery_soc <= self._battery_soc < self.warn_battery_soc
        ):
            warns.append(f"bateria baja {self._battery_soc:.0%}")
        if (
            self._motor_temp_c is not None
            and self.warn_motor_temp_c < self._motor_temp_c <= self.max_motor_temp_c
        ):
            warns.append(f"temperatura alta {self._motor_temp_c:.0f}C")
        return warns

    @property
    def triggered(self) -> bool:
        return self._latched

    def allows_motion(self) -> bool:
        return not self._latched and not self._critical_reasons()

    def acknowledge_recovery(self) -> bool:
        """Rearme explicito: solo si las lecturas actuales son seguras (no aviso)."""
        if self._fault:
            return False
        if self._battery_soc is not None and self._battery_soc < self.warn_battery_soc:
            return False
        if (
            self._motor_temp_c is not None
            and self._motor_temp_c > self.warn_motor_temp_c
        ):
            return False
        self._latched = False
        return True

    def status(self) -> dict[str, object]:
        return {
            "triggered": self._latched,
            "allows_motion": self.allows_motion(),
            "battery_soc": self._battery_soc,
            "motor_temp_c": self._motor_temp_c,
            "fault": self._fault,
            "critical_reasons": self._critical_reasons(),
            "warnings": self.warnings(),
            "auto_resume": False,
        }
