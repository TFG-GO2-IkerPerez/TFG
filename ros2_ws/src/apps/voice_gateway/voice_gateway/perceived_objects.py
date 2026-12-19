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
    0: ("primero", "primera", "primer"),
    1: ("segundo", "segunda"),
    2: ("tercero", "tercera"),
    3: ("cuarto", "cuarta"),
}

_CARDINAL_ORDINALS = {
    "uno": 0,
    "una": 0,
    "1": 0,
    "dos": 1,
    "2": 1,
    "tres": 2,
    "3": 2,
    "cuatro": 3,
    "4": 3,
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


def _requested_ordinal(text: str) -> int | None:
    for index, aliases in _ORDINALS.items():
        if any(_contains(text, alias) for alias in aliases):
            return index
    compact = text.strip()
    if compact in _CARDINAL_ORDINALS:
        return _CARDINAL_ORDINALS[compact]
    match = re.search(
        r"(?:opcion|numero|la|el)\s+(uno|una|dos|tres|cuatro|[1-4])(?:\b|$)",
        text,
    )
    return _CARDINAL_ORDINALS.get(match.group(1)) if match else None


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
    if abs(bearing) >= 155.0:
        return "detras de mi"
    if bearing > 0.0:
        return "a la izquierda"
    return "a la derecha"


_CLASS_LABELS = {
    "backpack": "mochila",
    "ball": "pelota",
    "bottle": "botella",
    "box": "caja",
    "cube": "cubo",
    "button": "boton",
    "chair": "silla",
    "cone": "cono",
    "cup": "taza",
    "inspection_zone": "zona de inspeccion",
    "marker": "marcador",
    "obstacle": "obstaculo",
    "person": "persona",
    "soft_object": "objeto blando",
    "tool": "herramienta",
    "tray": "bandeja",
    "charging_station": "estacion de carga",
    "safe_zone": "zona segura",
}

_COLOR_LABELS = {
    "orange": "naranja",
    "blue": "azul",
    "green": "verde",
    "red": "rojo",
    "yellow": "amarillo",
    "white": "blanco",
    "black": "negro",
    "gray": "gris",
}

_FEMININE_CLASSES = {
    "backpack",
    "ball",
    "bottle",
    "box",
    "chair",
    "charging_station",
    "cup",
    "person",
    "safe_zone",
    "tool",
    "tray",
}
_FEMININE_COLOR_LABELS = {
    "red": "roja",
    "yellow": "amarilla",
    "white": "blanca",
    "black": "negra",
}


def _natural_identifier_label(value: object) -> str:
    clean = re.sub(r"[_-]+\d+$", "", str(value or "").strip())
    clean = re.sub(
        r"^(?:discovery|semantic|simulation|sim|mock)[_-]+",
        "",
        clean,
        flags=re.IGNORECASE,
    )
    normalized = clean.replace("_", " ").replace("-", " ").strip().lower()
    tokens = normalized.split()
    object_class = next((token for token in tokens if token in _CLASS_LABELS), None)
    color = next((token for token in tokens if token in _COLOR_LABELS), None)
    if object_class:
        class_label = _CLASS_LABELS[object_class]
        color_label = (
            _FEMININE_COLOR_LABELS.get(color)
            if object_class in _FEMININE_CLASSES
            else None
        ) or _COLOR_LABELS.get(color or "", "")
        return f"{class_label} {color_label}".strip()
    return _CLASS_LABELS.get(normalized, normalized) or "objeto"


def human_object_label(item: dict[str, Any]) -> str:
    """Return a spoken label while keeping technical IDs in structured fields."""

    object_class = (
        str(item.get("object_class") or item.get("class") or item.get("kind") or "")
        .strip()
        .lower()
    )
    color = str(item.get("color") or "").strip().lower()
    class_label = _CLASS_LABELS.get(object_class)
    color_label = (
        _FEMININE_COLOR_LABELS.get(color) if object_class in _FEMININE_CLASSES else None
    ) or _COLOR_LABELS.get(color, color.replace("_", " "))
    if class_label:
        return f"{class_label} {color_label}".strip()

    raw_label = str(item.get("label") or "").strip()
    if raw_label:
        # Catalog labels may append an affordance explanation after a dash.
        label = re.split(r"\s+-\s+", raw_label, maxsplit=1)[0].strip()
        if label:
            return _natural_identifier_label(label)

    object_id = str(item.get("object_id") or item.get("name") or "objeto").strip()
    return _natural_identifier_label(object_id)


def describe_detection(item: dict[str, Any]) -> str:
    label = human_object_label(item)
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
        return "objeto no observado en la vista actual: actualiza la camara orbital antes de mover"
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
        ordinal_index = _requested_ordinal(normalized)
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
