"""Backend YOLO26 (Ultralytics) con import perezoso.

El paquete `ultralytics` NO se importa al cargar este modulo: solo cuando se
construye el backend real. Asi el resto del paquete (contratos, readiness, tests)
se importa en cualquier host sin la dependencia. La normalizacion de resultados
vive en `results_to_detections`, una funcion PURA que opera sobre objetos
duck-typed: se puede testear con Results falsos sin instalar Ultralytics ni
descargar pesos.

Licencia: Ultralytics es AGPL-3.0 / Enterprise. No se versionan pesos ni se
descargan en arranque seguro o en tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..contracts import BoundingBox2D, Detection2D
from .base import PerceptionConfigError

SUPPORTED_MODELS = ("yolo26n", "yolo26s")
DEFAULT_MODEL = "yolo26n"
CANONICAL_CLASS_ALIASES = {
    "sports ball": "ball",
    "bag": "backpack",
    "person": "person",
    "bottle": "bottle",
    "cup": "cup",
    "backpack": "backpack",
    "chair": "chair",
    "ball": "ball",
    "box": "box",
    "button": "button",
    "cone": "cone",
}


@dataclass(frozen=True)
class Yolo26Config:
    model: str = DEFAULT_MODEL
    weights_path: str | None = None
    device: str = "cpu"
    confidence: float = 0.35
    iou: float = 0.5
    max_fps: float = 10.0
    class_map: dict[int, str] = field(default_factory=dict)
    color_map: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.model not in SUPPORTED_MODELS:
            raise PerceptionConfigError(
                f"Modelo no soportado: {self.model}. Usa uno de {SUPPORTED_MODELS}."
            )
        if not (0.0 <= self.confidence <= 1.0):
            raise PerceptionConfigError("confidence debe estar en [0, 1].")
        if self.max_fps <= 0.0:
            raise PerceptionConfigError("max_fps debe ser > 0.")


def _coerce_scalar(value: Any) -> float:
    """Acepta tensores/np-arrays/listas de 1 elemento o escalares."""

    current = value
    # Desenvuelve [x] / [[x]] / tensores indexables hasta un escalar.
    for _ in range(4):
        if isinstance(current, (int, float)):
            return float(current)
        try:
            current = current[0]
        except (TypeError, IndexError, KeyError):
            break
    return float(current)


def _coerce_xyxy(value: Any) -> tuple[float, float, float, float]:
    current = value
    # xyxy real de ultralytics suele venir como [[x1,y1,x2,y2]].
    if hasattr(current, "tolist"):
        current = current.tolist()
    while (
        isinstance(current, (list, tuple))
        and len(current) == 1
        and isinstance(current[0], (list, tuple))
    ):
        current = current[0]
    x1, y1, x2, y2 = (float(component) for component in current[:4])
    return x1, y1, x2, y2


def canonical_class_name(raw_name: str) -> str:
    """Normalize detector labels to the stable HRI/perception taxonomy."""

    normalized = " ".join(raw_name.strip().lower().replace("_", " ").split())
    return CANONICAL_CLASS_ALIASES.get(normalized, normalized)


def results_to_detections(
    results: Any,
    *,
    class_map: dict[int, str] | None = None,
    color_map: dict[str, str] | None = None,
    min_confidence: float = 0.0,
) -> list[Detection2D]:
    """Convierte Results (reales o falsos) en Detection2D. Funcion pura.

    Contrato duck-typed por resultado: `.boxes` iterable; cada box con `.xyxy`,
    `.conf`, `.cls`. El nombre de clase sale de `class_map` o de `result.names`.
    """

    class_map = class_map or {}
    color_map = color_map or {}
    detections: list[Detection2D] = []
    for result in results:
        names = class_map or getattr(result, "names", {}) or {}
        boxes = getattr(result, "boxes", None)
        if boxes is None:
            continue
        for box in boxes:
            confidence = _coerce_scalar(box.conf)
            if confidence < min_confidence:
                continue
            class_id = int(_coerce_scalar(box.cls))
            object_class = canonical_class_name(
                str(names.get(class_id, f"class_{class_id}"))
            )
            x1, y1, x2, y2 = _coerce_xyxy(box.xyxy)
            detections.append(
                Detection2D(
                    object_class=object_class,
                    confidence=confidence,
                    bbox=BoundingBox2D(x1, y1, x2, y2),
                    color=color_map.get(object_class),
                )
            )
    return detections


class UltralyticsYolo26Backend:
    """Backend real. Importa `ultralytics` de forma perezosa y nunca descarga
    pesos: si `weights_path` no existe, falla claro (no auto-download)."""

    def __init__(self, config: Yolo26Config | None = None) -> None:
        self.config = config or Yolo26Config()
        self.name = self.config.model
        self._model: Any = None

    def is_ready(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        try:
            from ultralytics import YOLO  # type: ignore  # noqa: WPS433
        except Exception as exc:  # pragma: no cover - depende del host
            raise PerceptionConfigError(
                "El paquete 'ultralytics' no esta instalado. Es obligatorio para "
                "cualquier perfil HARDWARE_*. Instalalo en el host real (respetando "
                "la licencia AGPL/Enterprise); en simulacion/test usa el backend mock."
            ) from exc

        weights = self.config.weights_path or f"{self.config.model}.pt"
        # No auto-download: solo se construye YOLO si el fichero existe en local.
        # Asi ni los tests ni un arranque seguro pueden disparar una descarga.
        if not Path(weights).exists():
            raise PerceptionConfigError(
                f"Pesos no encontrados: {weights}. No se descargan automaticamente; "
                "provee el fichero de pesos del modelo en el host (weights_path)."
            )
        self._model = YOLO(weights)

    def detect(self, image: Any) -> list[Detection2D]:
        if self._model is None:
            raise PerceptionConfigError(
                "Backend YOLO26 no cargado. Llama a load() antes de detect()."
            )
        results = self._model.predict(  # pragma: no cover - requiere modelo real
            image,
            conf=self.config.confidence,
            iou=self.config.iou,
            device=self.config.device,
            verbose=False,
        )
        return results_to_detections(
            results,
            class_map=self.config.class_map,
            color_map=self.config.color_map,
            min_confidence=self.config.confidence,
        )
