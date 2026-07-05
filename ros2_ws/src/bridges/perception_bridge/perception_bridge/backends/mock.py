"""Backend determinista sin pesos, para tests y smoke.

No usa modelo ni red. Devuelve un guion fijo de detecciones (o el que se le
inyecte), de forma 100% reproducible. Sirve para validar el pipeline
contrato -> nodo -> inventario sin descargar YOLO26.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ..contracts import BoundingBox2D, Detection2D


def _default_script() -> list[list[Detection2D]]:
    return [
        [
            Detection2D(
                "ball", 0.91, BoundingBox2D(120, 200, 180, 260), color="orange"
            ),
            Detection2D(
                "bottle", 0.84, BoundingBox2D(300, 150, 340, 280), color="green"
            ),
            Detection2D("box", 0.78, BoundingBox2D(420, 220, 520, 320), color="blue"),
        ],
        [
            Detection2D(
                "ball", 0.88, BoundingBox2D(118, 205, 178, 262), color="orange"
            ),
            Detection2D("button", 0.72, BoundingBox2D(500, 180, 560, 250), color="red"),
        ],
    ]


class MockDetectorBackend:
    """Detector reproducible. Cicla por `script` frame a frame."""

    name = "mock"

    def __init__(self, script: Sequence[Sequence[Detection2D]] | None = None) -> None:
        self._script = [list(frame) for frame in (script or _default_script())]
        if not self._script:
            self._script = [[]]
        self._index = 0

    def is_ready(self) -> bool:
        return True

    def reset(self) -> None:
        self._index = 0

    def detect(self, image: Any = None) -> list[Detection2D]:
        frame = self._script[self._index % len(self._script)]
        self._index += 1
        # Copia defensiva: el llamante no debe mutar el guion interno.
        return list(frame)
