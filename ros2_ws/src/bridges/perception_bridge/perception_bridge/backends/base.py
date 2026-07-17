"""Protocolo de backend de deteccion. Sin ROS ni Ultralytics."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from ..contracts import Detection2D


class PerceptionConfigError(RuntimeError):
    """El backend no esta configurado/instalado para el perfil pedido."""


@runtime_checkable
class DetectorBackend(Protocol):
    """Contrato minimo de un detector 2D.

    `detect` recibe una imagen (lo que cada backend entienda: ndarray, ruta o un
    objeto de prueba) y devuelve detecciones 2D. Nunca devuelve coordenadas en
    metros: la localizacion 3D es responsabilidad del nodo, no del detector.
    """

    name: str

    def is_ready(self) -> bool: ...

    def detect(self, image: Any) -> list[Detection2D]: ...
