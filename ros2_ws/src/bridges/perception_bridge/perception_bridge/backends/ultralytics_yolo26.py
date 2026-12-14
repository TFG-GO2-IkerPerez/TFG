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

import hashlib
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..contracts import BoundingBox2D, Detection2D
from .base import PerceptionConfigError

SUPPORTED_MODELS = ("yolo26n", "yolo26s", "yoloe26s_lab")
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
CANONICAL_OBJECT_CLASSES = frozenset(CANONICAL_CLASS_ALIASES.values())
LABEL_COLOR_PREFIXES = frozenset(
    {"black", "blue", "brown", "green", "orange", "red", "white", "yellow"}
)


@dataclass(frozen=True)
class Yolo26Config:
    model: str = DEFAULT_MODEL
    weights_path: str | None = None
    device: str = "cpu"
    imgsz: int = 640
    confidence: float = 0.35
    iou: float = 0.5
    max_fps: float = 10.0
    max_detections: int = 100
    class_map: dict[int, str] = field(default_factory=dict)
    color_map: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.model not in SUPPORTED_MODELS:
            raise PerceptionConfigError(
                f"Modelo no soportado: {self.model}. Usa uno de {SUPPORTED_MODELS}."
            )
        if not math.isfinite(self.confidence) or not (0.0 <= self.confidence <= 1.0):
            raise PerceptionConfigError("confidence debe estar en [0, 1].")
        if not math.isfinite(self.iou) or not (0.0 <= self.iou <= 1.0):
            raise PerceptionConfigError("iou debe estar en [0, 1].")
        if (
            isinstance(self.imgsz, bool)
            or not isinstance(self.imgsz, int)
            or not 320 <= self.imgsz <= 2048
            or self.imgsz % 32 != 0
        ):
            raise PerceptionConfigError(
                "imgsz debe ser multiplo de 32 y estar entre 320 y 2048."
            )
        if not math.isfinite(self.max_fps) or self.max_fps <= 0.0:
            raise PerceptionConfigError("max_fps debe ser > 0.")
        if (
            isinstance(self.max_detections, bool)
            or not isinstance(self.max_detections, int)
            or self.max_detections <= 0
        ):
            raise PerceptionConfigError("max_detections debe ser > 0.")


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

    object_class, _color = canonical_label_parts(raw_name)
    return object_class


def canonical_label_parts(raw_name: str) -> tuple[str, str | None]:
    """Return the stable class and an optional explicit color prompt.

    Open-vocabulary profiles use labels such as ``green bottle`` and
    ``orange ball``. Only a known color followed by an already supported HRI
    class is split. A generic COCO class such as ``orange`` or ``mouse`` is
    deliberately preserved and can never become a ball by heuristic.
    """

    normalized = " ".join(raw_name.strip().lower().replace("_", " ").split())
    direct = CANONICAL_CLASS_ALIASES.get(normalized)
    if direct is not None:
        return direct, None
    color, separator, remainder = normalized.partition(" ")
    if separator and color in LABEL_COLOR_PREFIXES:
        canonical_remainder = CANONICAL_CLASS_ALIASES.get(remainder, remainder)
        if canonical_remainder in CANONICAL_OBJECT_CLASSES:
            return canonical_remainder, color
    return normalized, None


def _class_name(names: Any, class_id: int) -> str:
    """Read class names from mappings and sequence-based detector outputs."""

    fallback = f"class_{class_id}"
    if isinstance(names, Mapping):
        return str(names.get(class_id, fallback))
    if isinstance(names, Sequence) and not isinstance(names, (str, bytes)):
        try:
            return str(names[class_id])
        except IndexError:
            return fallback
    return fallback


def _coerce_track_id(value: Any) -> int | None:
    if value is None:
        return None
    try:
        numeric = _coerce_scalar(value)
    except (IndexError, KeyError, TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(numeric) or numeric < 0.0 or not numeric.is_integer():
        return None
    return int(numeric)


def results_to_detections(
    results: Any,
    *,
    class_map: dict[int, str] | None = None,
    color_map: dict[str, str] | None = None,
    min_confidence: float = 0.0,
    max_detections: int | None = None,
) -> list[Detection2D]:
    """Convierte Results (reales o falsos) en Detection2D. Funcion pura.

    Contrato duck-typed por resultado: `.boxes` iterable; cada box con `.xyxy`,
    `.conf`, `.cls`. El nombre de clase sale de `class_map` o de `result.names`.
    """

    if max_detections is not None and max_detections <= 0:
        raise ValueError("max_detections debe ser > 0 cuando se especifica.")
    class_map = class_map or {}
    color_map = color_map or {}
    detections: list[Detection2D] = []
    for result in results:
        names = class_map or getattr(result, "names", {}) or {}
        boxes = getattr(result, "boxes", None)
        if boxes is None:
            continue
        for box in boxes:
            try:
                confidence = _coerce_scalar(box.conf)
                class_value = _coerce_scalar(box.cls)
                x1, y1, x2, y2 = _coerce_xyxy(box.xyxy)
            except (
                AttributeError,
                IndexError,
                KeyError,
                TypeError,
                ValueError,
                OverflowError,
            ):
                continue
            if (
                not math.isfinite(confidence)
                or not math.isfinite(class_value)
                or not class_value.is_integer()
                or confidence < min_confidence
                or not all(math.isfinite(value) for value in (x1, y1, x2, y2))
                or x2 < x1
                or y2 < y1
            ):
                continue
            class_id = int(class_value)
            object_class, prompted_color = canonical_label_parts(
                _class_name(names, class_id)
            )
            detections.append(
                Detection2D(
                    object_class=object_class,
                    confidence=confidence,
                    bbox=BoundingBox2D(x1, y1, x2, y2),
                    color=color_map.get(object_class, prompted_color),
                    track_id=_coerce_track_id(getattr(box, "id", None)),
                )
            )
    detections.sort(
        key=lambda item: (
            -item.confidence,
            item.object_class,
            item.bbox.x_min,
            item.bbox.y_min,
            item.bbox.x_max,
            item.bbox.y_max,
            item.track_id if item.track_id is not None else -1,
        )
    )
    if max_detections is not None:
        return detections[:max_detections]
    return detections


class UltralyticsYolo26Backend:
    """Backend real. Importa `ultralytics` de forma perezosa y nunca descarga
    pesos: si `weights_path` no existe, falla claro (no auto-download)."""

    def __init__(self, config: Yolo26Config | None = None) -> None:
        self.config = config or Yolo26Config()
        self.name = self.config.model
        self._model: Any = None
        self._weights_name: str | None = None
        self._weights_sha256: str | None = None

    def is_ready(self) -> bool:
        return self._model is not None

    def identity(self) -> dict[str, object]:
        return {
            "model_profile": self.config.model,
            "weights_filename": self._weights_name,
            "weights_sha256": self._weights_sha256,
            "device": self.config.device,
            "image_size": self.config.imgsz,
        }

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
        weights_path = Path(weights).expanduser().resolve()
        if not weights_path.is_file():
            raise PerceptionConfigError(
                f"Pesos no encontrados: {weights}. No se descargan automaticamente; "
                "provee el fichero de pesos del modelo en el host (weights_path)."
            )
        digest = hashlib.sha256()
        with weights_path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        self._model = YOLO(str(weights_path))
        self._weights_name = weights_path.name
        self._weights_sha256 = digest.hexdigest()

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
            imgsz=self.config.imgsz,
            max_det=self.config.max_detections,
            verbose=False,
        )
        return results_to_detections(
            results,
            class_map=self.config.class_map,
            color_map=self.config.color_map,
            min_confidence=self.config.confidence,
            max_detections=self.config.max_detections,
        )
