from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Any


_COLOR_ALIASES: dict[str, tuple[str, ...]] = {
    "orange": ("orange", "naranja", "naranjas"),
    "green": ("green", "verde", "verdes"),
    "blue": ("blue", "azul", "azules"),
    "red": ("red", "rojo", "roja", "rojos", "rojas"),
    "yellow": ("yellow", "amarillo", "amarilla", "amarillos", "amarillas"),
    "black": ("black", "negro", "negra", "negros", "negras"),
    "white": ("white", "blanco", "blanca", "blancos", "blancas"),
    "gray": ("gray", "grey", "gris", "grises"),
}

_ORDINALS: dict[int, tuple[str, ...]] = {
    0: ("primero", "primera", "primer", "uno", "una"),
    1: ("segundo", "segunda", "dos"),
    2: ("tercero", "tercera", "tres"),
}


def _normalize(text: str) -> str:
    lowered = text.strip().lower()
    without_accents = "".join(
        char
        for char in unicodedata.normalize("NFD", lowered)
        if unicodedata.category(char) != "Mn"
    )
    return re.sub(r"\s+", " ", without_accents)


def _contains(text: str, phrase: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text))


def _float(value: Any, fallback: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _position_label(item: dict[str, Any]) -> str | None:
    if "bearing_deg" not in item:
        return None
    bearing = _float(item.get("bearing_deg"), float("nan"))
    if not math.isfinite(bearing):
        return None
    if abs(bearing) <= 25.0:
        return "delante"
    if bearing > 0.0:
        return "a la izquierda"
    return "a la derecha"


def describe_detection(item: dict[str, Any]) -> str:
    label = str(item.get("label") or item.get("object_id") or "objeto")
    distance = _float(item.get("distance_m"), -1.0)
    position = _position_label(item)
    details: list[str] = []
    if position:
        details.append(position)
    if math.isfinite(distance) and distance >= 0.0:
        details.append(f"a {distance:.1f} metros")
    return f"{label}, {', '.join(details)}" if details else label


def motion_target_ready(item: dict[str, Any]) -> bool:
    if bool(item.get("stale", False)):
        return False
    if item.get("observed_in_current_frame") is False:
        return False
    if "motion_target_ready" in item:
        return bool(item.get("motion_target_ready"))
    if "validated" in item:
        return bool(item.get("validated"))
    return False


def semantic_object_ready(item: dict[str, Any]) -> bool:
    """True para dialogo fiable, independiente de la autoridad espacial."""

    if bool(item.get("stale", False)):
        return False
    if item.get("observed_in_current_frame") is False:
        return False
    if "semantic_validated" in item:
        return bool(item.get("semantic_validated"))
    return bool(item.get("validated", False))


def motion_block_reason(item: dict[str, Any]) -> str:
    if bool(item.get("stale", False)) or item.get("observed_in_current_frame") is False:
        return (
            "objeto no observado en el frame actual: repite el barrido antes de mover"
        )
    spatial = item.get("spatial_validation")
    if isinstance(spatial, dict):
        reason = str(spatial.get("reason") or "").strip()
        if reason:
            return reason
    if not bool(item.get("localized", True)):
        return "deteccion 2D: informa, pero no autoriza coordenadas"
    return "necesita validacion espacial antes de autorizar movimiento"


@dataclass(frozen=True)
class PerceivedObjectResolution:
    status: str
    selected: dict[str, Any] | None
    candidates: tuple[dict[str, Any], ...]
    reason: str

    @property
    def resolved(self) -> bool:
        return self.status == "resolved" and self.selected is not None


def resolve_perceived_object(
    inventory: dict[str, Any] | None,
    *,
    text: str,
    object_class: str,
    allowed_object_ids: set[str] | None = None,
) -> PerceivedObjectResolution:
    if not isinstance(inventory, dict) or not bool(
        inventory.get("semantic_available", inventory.get("available"))
    ):
        return PerceivedObjectResolution(
            status="unavailable",
            selected=None,
            candidates=(),
            reason="No hay un inventario perceptivo disponible.",
        )

    normalized = _normalize(text)
    raw_detections = inventory.get("detections")
    if not isinstance(raw_detections, list):
        raw_detections = []
    detections = [
        dict(item)
        for item in raw_detections
        if isinstance(item, dict)
        and str(item.get("object_class") or "") == object_class
        and (
            allowed_object_ids is None
            or str(item.get("object_id") or "") in allowed_object_ids
        )
    ]
    if not detections:
        return PerceivedObjectResolution(
            status="not_found",
            selected=None,
            candidates=(),
            reason=f"No se ha observado ningun objeto de clase {object_class}.",
        )

    identity_matches = []
    for item in detections:
        raw_aliases = item.get("aliases")
        aliases = raw_aliases if isinstance(raw_aliases, (list, tuple)) else []
        identities = [item.get("object_id"), item.get("label"), *aliases]
        if any(
            _contains(normalized, _normalize(str(identity)))
            for identity in identities
            if str(identity or "").strip()
        ):
            identity_matches.append(item)
    if identity_matches:
        detections = identity_matches

    requested_color = next(
        (
            canonical
            for canonical, aliases in _COLOR_ALIASES.items()
            if any(_contains(normalized, alias) for alias in aliases)
        ),
        None,
    )
    if requested_color:
        detections = [
            item
            for item in detections
            if str(item.get("color") or "").lower() == requested_color
        ]

    if any(
        _contains(normalized, phrase)
        for phrase in ("izquierda", "a mi izquierda", "lado izquierdo")
    ):
        detections = [
            item for item in detections if _float(item.get("bearing_deg"), 0.0) > 5.0
        ]
    elif any(
        _contains(normalized, phrase)
        for phrase in ("derecha", "a mi derecha", "lado derecho")
    ):
        detections = [
            item for item in detections if _float(item.get("bearing_deg"), 0.0) < -5.0
        ]
    elif any(
        _contains(normalized, phrase)
        for phrase in ("delante", "frente", "enfrente", "frontal")
    ):
        detections = [
            item
            for item in detections
            if abs(_float(item.get("bearing_deg"), 180.0)) <= 45.0
        ]
    elif any(
        _contains(normalized, phrase) for phrase in ("detras", "atras", "parte trasera")
    ):
        detections = [
            item
            for item in detections
            if abs(_float(item.get("bearing_deg"), 0.0)) >= 135.0
        ]

    detections.sort(
        key=lambda item: (
            _float(item.get("distance_m"), 999.0),
            str(item.get("object_id") or ""),
        )
    )

    if detections and any(
        _contains(normalized, phrase)
        for phrase in ("mas cercana", "mas cercano", "la cercana", "el cercano")
    ):
        detections = detections[:1]
    elif detections and any(
        _contains(normalized, phrase)
        for phrase in ("mas lejana", "mas lejano", "la lejana", "el lejano")
    ):
        detections = detections[-1:]
    else:
        ordinal_index = next(
            (
                index
                for index, aliases in _ORDINALS.items()
                if any(_contains(normalized, alias) for alias in aliases)
            ),
            None,
        )
        if ordinal_index is not None:
            detections = (
                [detections[ordinal_index]] if ordinal_index < len(detections) else []
            )

    ready_detections = [item for item in detections if motion_target_ready(item)]
    if ready_detections:
        detections = ready_detections

    if len(detections) == 1:
        selected = detections[0]
        if not motion_target_ready(selected):
            return PerceivedObjectResolution(
                status="observed_not_motion_ready",
                selected=selected,
                candidates=(selected,),
                reason=motion_block_reason(selected),
            )
        return PerceivedObjectResolution(
            status="resolved",
            selected=selected,
            candidates=(selected,),
            reason=f"Instancia resuelta: {describe_detection(selected)}.",
        )
    if not detections:
        return PerceivedObjectResolution(
            status="not_found",
            selected=None,
            candidates=(),
            reason="No hay ningun objeto que coincida con esa descripcion.",
        )
    return PerceivedObjectResolution(
        status="ambiguous",
        selected=None,
        candidates=tuple(detections),
        reason="Hay varias instancias compatibles; falta una referencia concreta.",
    )


def perception_parameters(item: dict[str, Any]) -> dict[str, Any]:
    allowed: dict[str, Any] = {
        "object_id": str(item.get("object_id") or ""),
        "target_name": str(item.get("object_id") or ""),
        "object_class": str(item.get("object_class") or "unknown"),
        "color": str(item.get("color") or ""),
        "perception_source": str(item.get("source") or "perception_inventory"),
        "perception_confidence": _float(item.get("confidence"), 0.0),
        "perception_validated": bool(item.get("validated", False)),
    }
    approach_goal = item.get("approach_goal")
    if isinstance(approach_goal, dict):
        for key in ("x_m", "y_m", "yaw_deg"):
            if key in approach_goal:
                allowed[key] = _float(approach_goal.get(key), 0.0)
    return allowed
