"""Gate de calidad de localizacion para navegacion mapeada (P5). Pura, offline.

La navegacion real mapeada (uSLAM/Nav2) solo es segura con una localizacion fiable.
Este gate bloquea la navegacion si la calidad de localizacion cae por debajo de un
umbral o es desconocida (fail-safe). Por debajo del umbral solo deberian permitirse
relocalizar y parar, no navegar a un objetivo.

`quality` es un escalar en [0,1] (p. ej. derivado de la covarianza o del score del
uslam_server). La parada nunca depende de este gate.

Credito (idea reimplementada, sin copiar codigo): flujo de localizacion de
legion1581/unitree_ui (MIT) y patrones de Nav2/localizacion de
abizovnuralem/go2_ros2_sdk (BSD-2).
"""

from __future__ import annotations


class LocalizationQualityGate:
    def __init__(self, *, min_quality: float = 0.6) -> None:
        if not 0.0 <= min_quality <= 1.0:
            raise ValueError("min_quality debe estar en [0, 1].")
        self.min_quality = float(min_quality)
        self._quality: float | None = None

    def update(self, quality: float | None) -> None:
        self._quality = float(quality) if quality is not None else None

    @property
    def quality(self) -> float | None:
        return self._quality

    def allows_navigation(self) -> bool:
        return self._quality is not None and self._quality >= self.min_quality

    def status(self) -> dict[str, object]:
        return {
            "min_quality": self.min_quality,
            "current_quality": self._quality,
            "allows_navigation": self.allows_navigation(),
        }
