"""Backends de deteccion del perception_bridge.

`base` y `mock` no tienen dependencias externas. `ultralytics_yolo26` importa
`ultralytics` de forma perezosa (solo al construir/cargar el backend real).
"""

from __future__ import annotations

from .base import DetectorBackend, PerceptionConfigError
from .mock import MockDetectorBackend

__all__ = [
    "DetectorBackend",
    "PerceptionConfigError",
    "MockDetectorBackend",
]
