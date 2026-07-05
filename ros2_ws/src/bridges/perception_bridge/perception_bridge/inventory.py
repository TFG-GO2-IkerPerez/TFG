"""Ensamblado puro de inventario a partir de detecciones/observaciones.

Aqui vive la logica que SI se testea (ids estables, ambiguedad por clase+color,
2D sin coordenadas vs 3D con coordenadas). El nodo ROS solo orquesta IO.
"""

from __future__ import annotations

from collections import Counter

from .contracts import (
    Detection2D,
    LocalizedObservation,
    PerceivedObject,
    PerceptionInventory,
)


def _color_key(color: str | None) -> str:
    return color or "sincolor"


def _assign_ids(
    classes_colors: list[tuple[str, str]],
) -> list[tuple[str, bool]]:
    """Devuelve (object_id, ambiguous) por deteccion, en orden de entrada.

    Ambiguo = hay mas de un objeto con la misma (clase, color). El id es estable
    y legible: `clase_color_n` (n incrementa por grupo).
    """

    totals = Counter(classes_colors)
    seen: Counter[tuple[str, str]] = Counter()
    out: list[tuple[str, bool]] = []
    for key in classes_colors:
        seen[key] += 1
        object_class, color = key
        ordinal = seen[key]
        object_id = f"{object_class}_{color}_{ordinal}"
        out.append((object_id, totals[key] > 1))
    return out


def build_2d_inventory(
    detections: list[Detection2D],
    *,
    updated_at: str,
    scenario: str | None = None,
    source: str = "perception_bridge_2d",
) -> PerceptionInventory:
    """Inventario SOLO 2D: bbox/clase/confianza, sin x_m/y_m ni approach_goal.

    Es lo que se publica cuando no hay depth/CameraInfo/TF validos. Nunca
    autoriza un objetivo navegable.
    """

    keys = [(det.object_class, _color_key(det.color)) for det in detections]
    ids = _assign_ids(keys)
    objects = tuple(
        PerceivedObject.from_detection(
            det,
            object_id=object_id,
            ambiguous=ambiguous,
            source=source,
        )
        for det, (object_id, ambiguous) in zip(detections, ids)
    )
    return PerceptionInventory(
        detections=objects,
        updated_at=updated_at,
        scenario=scenario,
        mode="detecting_2d",
        source=source,
        available=True,
        requires_real_perception_replacement=False,
    )


def build_localized_inventory(
    observations: list[LocalizedObservation],
    *,
    updated_at: str,
    scenario: str | None = None,
    source: str = "perception_bridge_3d",
    min_confidence: float = 0.5,
) -> PerceptionInventory:
    """Inventario 3D: incluye coordenadas porque hay localizacion validada."""

    keys = [
        (obs.detection.object_class, _color_key(obs.detection.color))
        for obs in observations
    ]
    ids = _assign_ids(keys)
    objects = tuple(
        PerceivedObject.from_observation(
            obs,
            object_id=object_id,
            ambiguous=ambiguous,
            min_confidence=min_confidence,
        )
        for obs, (object_id, ambiguous) in zip(observations, ids)
    )
    return PerceptionInventory(
        detections=objects,
        updated_at=updated_at,
        scenario=scenario,
        mode="localized_3d",
        source=source,
        available=True,
        requires_real_perception_replacement=False,
    )
