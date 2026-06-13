"""Precondicion de modo de movimiento Sport del Go2 (P5). Logica pura, offline.

Sport Mode solo acepta `Move` si el robot esta en el modo de control adecuado
(p. ej. "ai"/"normal"); en el modo equivocado el Move falla. Antes de mover hay
que confirmar el modo (lo conmuta el motion_switcher). `go2_bridge.yaml` ya marca
`ai_mode_required: true`.

Este gate bloquea el movimiento si el modo actual no es el requerido o es
desconocido (fail-safe). La parada nunca depende de este gate.

Credito (idea reimplementada, sin copiar codigo): manejo de motion_switcher de
abizovnuralem/go2_ros2_sdk (BSD-2).
"""

from __future__ import annotations


class MotionModeGate:
    def __init__(self, *, required_mode: str = "ai") -> None:
        self.required_mode = str(required_mode)
        self._mode: str | None = None

    def update(self, mode: str | None) -> None:
        self._mode = str(mode) if mode is not None else None

    @property
    def mode(self) -> str | None:
        return self._mode

    def allows_motion(self) -> bool:
        return self._mode is not None and self._mode == self.required_mode

    def status(self) -> dict[str, object]:
        return {
            "required_mode": self.required_mode,
            "current_mode": self._mode,
            "allows_motion": self.allows_motion(),
        }
