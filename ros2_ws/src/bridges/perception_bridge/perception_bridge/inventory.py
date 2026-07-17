"""Ensamblado puro de inventario a partir de detecciones/observaciones.

Aqui vive la logica que SI se testea (ids estables, ambiguedad por clase+color,
2D sin coordenadas vs 3D con coordenadas). El nodo ROS solo orquesta IO.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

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

    Ambiguo = hay mas de un objeto con la misma (clase, color). El id es
    determinista y legible dentro del frame: `clase_color_n`. No representa un
    track persistente; esa garantia requiere el registro espacial localizado.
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


def build_mixed_inventory(
    localized_objects: tuple[PerceivedObject, ...],
    detections_2d: list[Detection2D],
    *,
    updated_at: str,
    scenario: str | None = None,
    source: str = "perception_bridge_mixed",
) -> PerceptionInventory:
    """Conserva el mapa localizado y anade observaciones 2D no navegables.

    Durante un barrido puede localizarse solo parte de lo visible. Ocultar el
    resto haria que el inventario negara objetos realmente detectados; asignarles
    coordenadas seria inseguro. Los IDs ``*_2d_*`` evitan confundirlos con los
    tracks espaciales persistentes.
    """

    keys = [
        (item.object_class, _color_key(item.color)) for item in localized_objects
    ] + [(item.object_class, _color_key(item.color)) for item in detections_2d]
    totals = Counter(keys)
    localized = tuple(
        replace(
            item,
            ambiguous=totals[(item.object_class, _color_key(item.color))] > 1,
        )
        for item in localized_objects
    )
    seen_2d: Counter[tuple[str, str]] = Counter()
    observed_2d = []
    for detection in detections_2d:
        key = (detection.object_class, _color_key(detection.color))
        seen_2d[key] += 1
        object_id = f"{key[0]}_{key[1]}_2d_{seen_2d[key]}"
        observed_2d.append(
            PerceivedObject.from_detection(
                detection,
                object_id=object_id,
                ambiguous=totals[key] > 1,
                source="yolo26_perception_2d_unlocalized",
            )
        )
    return PerceptionInventory(
        detections=(*localized, *observed_2d),
        updated_at=updated_at,
        scenario=scenario,
        mode="mixed_spatial_2d" if observed_2d else "localized_3d",
        source=source,
        available=True,
        requires_real_perception_replacement=False,
    )
