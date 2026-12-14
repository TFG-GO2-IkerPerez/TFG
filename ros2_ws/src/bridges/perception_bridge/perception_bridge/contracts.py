"""Contratos tipados de percepcion, sin dependencias ROS ni Ultralytics.

Este modulo es el corazon del paquete: define la deteccion 2D, la observacion
localizada en 3D y el inventario semantico que se publica en
`/tfg/perception/detections`. Se mantiene puro (solo stdlib) para poder probarlo
en Windows sin ROS ni modelos.

Invariante de seguridad clave: una deteccion 2D NUNCA expone `x_m`, `y_m` ni
`approach_goal`. Esas coordenadas solo aparecen cuando existe una localizacion 3D
validada (depth + CameraInfo + TF o fusion lidar). Asi el HRI/SafetySupervisor no
puede confundir una caja 2D con un objetivo navegable.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

PERCEPTION_INVENTORY_SCHEMA = "tfg.perception.inventory.v1"
PERCEPTION_INVENTORY_TOPIC = "/tfg/perception/detections"

SPATIAL_VALIDATION_SOURCES: dict[str, str] = {
    "depth_camera_info_tf": "depth_tf",
    "depth_tf": "depth_tf",
    "yolo26_depth_camera_info_tf": "depth_tf",
    "yolo26_external_rgbd_map": "external_rgbd_map",
    "lidar_fusion": "lidar",
    "pointcloud_fusion": "lidar",
    "scan_fusion": "lidar",
    "yolo26_lidar_fusion": "lidar",
}

# Affordances conservadoras por clase. Duplicado a proposito respecto a
# mock_hw.environment_discovery: el bridge de percepcion REAL no debe depender del
# mock de simulacion. DEBE mantenerse en sincronia con _CLASS_AFFORDANCES de
# environment_discovery.py (anti-drift documentado en la nota de coordinacion).
# Una clase desconocida cae a solo-lectura. La mochila solo anuncia manipulacion
# condicionada a validacion D1 (peso/contenido desconocidos en reconocimiento).
CLASS_AFFORDANCES: dict[str, tuple[str, ...]] = {
    "ball": ("approach", "take_snapshot", "inspect_object", "push_object"),
    "bottle": ("approach", "take_snapshot", "inspect_object", "grasp_object"),
    "box": ("approach", "take_snapshot", "inspect_object"),
    "button": ("approach", "take_snapshot", "press_button"),
    "cone": ("approach", "take_snapshot", "inspect_object"),
    "backpack": ("approach", "take_snapshot", "inspect_object", "hold_if_d1_validated"),
    "chair": ("approach", "take_snapshot", "inspect_object"),
    "cup": ("approach", "take_snapshot", "inspect_object", "hold_if_d1_validated"),
    "person": (
        "approach",
        "conversation",
        "report_status",
        "ask_for_permission",
        "take_snapshot_with_permission",
    ),
}
_DEFAULT_AFFORDANCES = ("approach", "take_snapshot", "inspect_object")

# Distancia de seguridad de aproximacion por clase (m): el approach_goal se calcula
# para DETENERSE a esta distancia del objeto, nunca en contacto. Una persona exige
# una distancia social mayor; el resto se aproxima mas (sin tocar). El contacto
# (empujar/agarrar/pulsar) es una accion aparte, solo para clases manipulables.
DEFAULT_STAND_OFF_M = 0.55
PERSON_STAND_OFF_M = 1.0
STAND_OFF_BY_CLASS: dict[str, float] = {"person": PERSON_STAND_OFF_M}


def affordances_for_class(object_class: str) -> tuple[str, ...]:
    return CLASS_AFFORDANCES.get(object_class, _DEFAULT_AFFORDANCES)


def stand_off_for_class(object_class: str) -> float:
    """Distancia de parada segura al aproximarse a un objeto de esta clase."""
    return STAND_OFF_BY_CLASS.get(object_class, DEFAULT_STAND_OFF_M)


def clamp_confidence(value: Any) -> float:
    try:
        raw = float(value)
    except (TypeError, ValueError):
        raw = 0.0
    if not math.isfinite(raw):
        return 0.0
    return round(max(0.0, min(1.0, raw)), 4)


def spatial_validation_modality(source: str) -> str | None:
    """Devuelve la modalidad espacial fiable declarada para una fuente."""

    normalized = (source or "").strip().lower()
    return SPATIAL_VALIDATION_SOURCES.get(normalized)


def is_spatially_validated_source(source: str) -> bool:
    """True si la fuente combina vision con geometria real util para movimiento."""

    return spatial_validation_modality(source) is not None


@dataclass(frozen=True)
class BoundingBox2D:
    """Caja en pixeles de imagen (esquina superior-izquierda a inferior-derecha)."""

    x_min: float
    y_min: float
    x_max: float
    y_max: float

    def __post_init__(self) -> None:
        if not all(
            math.isfinite(value)
            for value in (self.x_min, self.y_min, self.x_max, self.y_max)
        ):
            raise ValueError("BoundingBox2D requiere coordenadas finitas.")
        if self.x_max < self.x_min or self.y_max < self.y_min:
            raise ValueError("BoundingBox2D invalida: max debe ser >= min.")

    @property
    def width(self) -> float:
        return self.x_max - self.x_min

    @property
    def height(self) -> float:
        return self.y_max - self.y_min

    @property
    def area(self) -> float:
        return self.width * self.height

    @property
    def center(self) -> tuple[float, float]:
        return ((self.x_min + self.x_max) / 2.0, (self.y_min + self.y_max) / 2.0)

    def to_dict(self) -> dict[str, float]:
        return {
            "x_min": round(self.x_min, 2),
            "y_min": round(self.y_min, 2),
            "x_max": round(self.x_max, 2),
            "y_max": round(self.y_max, 2),
        }


@dataclass(frozen=True)
class Detection2D:
    """Deteccion 2D cruda de un detector. Sin pose en metros: solo imagen."""

    object_class: str
    confidence: float
    bbox: BoundingBox2D
    color: str | None = None
    track_id: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "confidence", clamp_confidence(self.confidence))
        if not self.object_class:
            raise ValueError("Detection2D requiere object_class no vacio.")

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "object_class": self.object_class,
            "confidence": self.confidence,
            "bbox": self.bbox.to_dict(),
        }
        if self.color is not None:
            data["color"] = self.color
        if self.track_id is not None:
            data["track_id"] = self.track_id
        return data


@dataclass(frozen=True)
class CameraIntrinsics:
    fx: float
    fy: float
    cx: float
    cy: float
    width: int
    height: int

    def is_valid(self) -> bool:
        return (
            all(math.isfinite(value) for value in (self.fx, self.fy, self.cx, self.cy))
            and self.fx > 0.0
            and self.fy > 0.0
            and self.width > 0
            and self.height > 0
            and 0.0 <= self.cx <= self.width
            and 0.0 <= self.cy <= self.height
        )


@dataclass(frozen=True)
class LocalizedObservation:
    """Deteccion 2D ya proyectada a un frame metrico (map/base_link).

    Solo se crea cuando hay depth + CameraInfo + TF validos o fusion lidar. La
    presencia de esta estructura autoriza a exponer coordenadas, pero no cuenta
    como objetivo fisico hasta que `source` este en SPATIAL_VALIDATION_SOURCES.
    """

    detection: Detection2D
    x_m: float
    y_m: float
    distance_m: float | None
    bearing_deg: float | None
    frame_id: str
    source: str
    approach_goal: dict[str, float] = field(default_factory=dict)
    # An external RGB-D camera can place an object in `map` even while the Go2
    # has not published a fresh map->base transform.  Coordinates remain
    # observable in that case, but an approach goal is deliberately absent.
    robot_pose_ready: bool = True

    def __post_init__(self) -> None:
        if not self.frame_id.strip():
            raise ValueError("LocalizedObservation requiere frame_id.")
        if not self.source.strip():
            raise ValueError("LocalizedObservation requiere source de localizacion.")
        if not all(math.isfinite(value) for value in (self.x_m, self.y_m)):
            raise ValueError("LocalizedObservation requiere coordenadas map finitas.")
        has_relative_geometry = (
            self.distance_m is not None or self.bearing_deg is not None
        )
        if has_relative_geometry:
            if self.distance_m is None or self.bearing_deg is None:
                raise ValueError(
                    "LocalizedObservation requiere distancia y rumbo juntos."
                )
            if not all(
                math.isfinite(value) for value in (self.distance_m, self.bearing_deg)
            ):
                raise ValueError(
                    "LocalizedObservation requiere geometria relativa finita."
                )
            if self.distance_m < 0.0:
                raise ValueError("LocalizedObservation requiere distancia no negativa.")
        elif self.robot_pose_ready:
            raise ValueError(
                "LocalizedObservation con pose de robot requiere distancia y rumbo."
            )
        if self.approach_goal:
            if not self.robot_pose_ready:
                raise ValueError("approach_goal requiere una pose fresca del robot.")
            required = ("x_m", "y_m", "yaw_deg")
            if not all(key in self.approach_goal for key in required):
                raise ValueError("approach_goal requiere x_m, y_m e yaw_deg.")
            if not all(
                isinstance(value, (int, float)) and math.isfinite(float(value))
                for value in self.approach_goal.values()
            ):
                raise ValueError("approach_goal requiere valores finitos.")


@dataclass(frozen=True)
class PerceivedObject:
    """Item de inventario serializable, compatible con tfg.perception.inventory.v1.

    Construir con `from_detection` (2D, sin coords) o `from_observation` (3D,
    con coords). `to_dict` solo incluye x_m/y_m/approach_goal cuando hay
    localizacion: regla dura de seguridad sim-to-real.
    """

    object_id: str
    label: str
    object_class: str
    confidence: float
    affordances: tuple[str, ...]
    ambiguous: bool = False
    color: str | None = None
    risk: str = "unknown"
    localized: bool = False
    validated: bool = False
    distance_m: float | None = None
    bearing_deg: float | None = None
    x_m: float | None = None
    y_m: float | None = None
    approach_goal: dict[str, float] | None = None
    frame_id: str | None = None
    source: str = "perception_2d"
    bbox: BoundingBox2D | None = None
    temporal_stability_required: bool = False
    temporal_stable: bool = True
    consecutive_valid_observations: int = 0
    observation_span_s: float = 0.0
    position_spread_m: float | None = None
    robot_pose_ready: bool = False

    @property
    def motion_target_ready(self) -> bool:
        return (
            self.localized
            and self.validated
            and is_spatially_validated_source(self.source)
            and self.robot_pose_ready
            and (not self.temporal_stability_required or self.temporal_stable)
        )

    @classmethod
    def from_detection(
        cls,
        detection: Detection2D,
        *,
        object_id: str,
        label: str | None = None,
        ambiguous: bool = False,
        risk: str = "unknown",
        source: str = "perception_2d",
    ) -> "PerceivedObject":
        return cls(
            object_id=object_id,
            label=label or object_id,
            object_class=detection.object_class,
            confidence=detection.confidence,
            affordances=affordances_for_class(detection.object_class),
            ambiguous=ambiguous,
            color=detection.color,
            risk=risk,
            localized=False,
            validated=False,
            source=source,
            bbox=detection.bbox,
            robot_pose_ready=False,
        )

    @classmethod
    def from_observation(
        cls,
        observation: LocalizedObservation,
        *,
        object_id: str,
        label: str | None = None,
        ambiguous: bool = False,
        risk: str = "unknown",
        min_confidence: float = 0.5,
        temporal_stability_required: bool = False,
        temporal_stable: bool = True,
        consecutive_valid_observations: int = 1,
        observation_span_s: float = 0.0,
        position_spread_m: float | None = 0.0,
    ) -> "PerceivedObject":
        detection = observation.detection
        # Ambiguedad semantica y validez perceptiva son conceptos distintos.
        # Dos botellas iguales pueden estar bien localizadas; el HRI pedira al
        # usuario que elija una, pero no debe ocultarlas como detecciones invalidas.
        validated = (
            detection.confidence >= min_confidence
            and is_spatially_validated_source(observation.source)
        )
        return cls(
            object_id=object_id,
            label=label or object_id,
            object_class=detection.object_class,
            confidence=detection.confidence,
            affordances=affordances_for_class(detection.object_class),
            ambiguous=ambiguous,
            color=detection.color,
            risk=risk,
            localized=True,
            validated=validated,
            distance_m=(
                round(observation.distance_m, 3)
                if observation.distance_m is not None
                else None
            ),
            bearing_deg=(
                round(observation.bearing_deg, 1)
                if observation.bearing_deg is not None
                else None
            ),
            x_m=round(observation.x_m, 3),
            y_m=round(observation.y_m, 3),
            approach_goal=dict(observation.approach_goal) or None,
            frame_id=observation.frame_id,
            source=observation.source,
            bbox=detection.bbox,
            temporal_stability_required=temporal_stability_required,
            temporal_stable=temporal_stable,
            consecutive_valid_observations=max(0, int(consecutive_valid_observations)),
            observation_span_s=max(0.0, float(observation_span_s)),
            position_spread_m=position_spread_m,
            robot_pose_ready=observation.robot_pose_ready,
        )

    def spatial_validation(self) -> dict[str, Any]:
        modality = spatial_validation_modality(self.source)
        if not self.localized:
            status = "not_localized"
            reason = "deteccion 2D: informa, pero no autoriza coordenadas"
        elif modality is None:
            status = "untrusted_spatial_source"
            reason = "la fuente espacial no esta declarada como valida"
        elif not self.validated:
            status = "not_validated"
            reason = "confianza insuficiente o validacion espacial fallida"
        elif not self.robot_pose_ready:
            status = "robot_pose_unavailable"
            reason = (
                "objeto localizado en el mapa; falta una pose fresca del Go2 "
                "para aproximarse"
            )
        elif self.temporal_stability_required and not self.temporal_stable:
            status = "temporally_unstable"
            reason = "la posicion aun no acumula observaciones consecutivas estables"
        else:
            status = "validated"
            reason = (
                "fuente espacial, confianza y estabilidad temporal suficientes"
                if self.temporal_stability_required
                else "fuente espacial fiable y confianza suficiente"
            )
        return {
            "source": self.source,
            "modality": modality or "none",
            "status": status,
            "motion_target_ready": self.motion_target_ready,
            "reason": reason,
            "temporal_stability_required": self.temporal_stability_required,
            "temporal_stable": self.temporal_stable,
        }

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "object_id": self.object_id,
            "name": self.object_id,
            "label": self.label,
            "object_class": self.object_class,
            "confidence": round(self.confidence, 4),
            "affordances": list(self.affordances),
            "ambiguous": self.ambiguous,
            "localized": self.localized,
            "validated": self.validated,
            "motion_target_ready": self.motion_target_ready,
            "robot_pose_ready": self.robot_pose_ready,
            "approach_goal_ready": bool(self.approach_goal),
            "risk": self.risk,
            "source": self.source,
            "spatial_validation": self.spatial_validation(),
        }
        if self.localized:
            data["temporal_stability"] = {
                "required": self.temporal_stability_required,
                "stable": self.temporal_stable,
                "consecutive_valid_observations": (self.consecutive_valid_observations),
                "observation_span_s": round(self.observation_span_s, 3),
                "position_spread_m": (
                    None
                    if self.position_spread_m is None
                    else round(self.position_spread_m, 4)
                ),
            }
        if self.color is not None:
            data["color"] = self.color
        if self.bbox is not None:
            data["bbox"] = self.bbox.to_dict()
        # Coordenadas SOLO si hay localizacion 3D. Nunca inventamos pose en 2D.
        if self.localized:
            for key, value in (
                ("distance_m", self.distance_m),
                ("bearing_deg", self.bearing_deg),
                ("x_m", self.x_m),
                ("y_m", self.y_m),
                ("frame_id", self.frame_id),
            ):
                if value is not None:
                    data[key] = value
            if self.approach_goal:
                data["approach_goal"] = dict(self.approach_goal)
        return data


@dataclass(frozen=True)
class PerceptionInventory:
    """Inventario semantico publicado en /tfg/perception/detections."""

    detections: tuple[PerceivedObject, ...]
    updated_at: str
    scenario: str | None = None
    mode: str = "real_perception"
    source: str = "perception_bridge"
    available: bool = True
    requires_real_perception_replacement: bool = False

    def summary(self) -> dict[str, Any]:
        classes = Counter(item.object_class for item in self.detections)
        colors = Counter((item.color or "unknown") for item in self.detections)
        return {
            "classes": dict(sorted(classes.items())),
            "colors": dict(sorted(colors.items())),
            "ambiguous_count": sum(1 for item in self.detections if item.ambiguous),
            "validated_count": sum(1 for item in self.detections if item.validated),
            "motion_ready_count": sum(
                1 for item in self.detections if item.motion_target_ready
            ),
            "robot_pose_ready_count": sum(
                1 for item in self.detections if item.robot_pose_ready
            ),
            "localized_count": sum(1 for item in self.detections if item.localized),
        }

    def to_dict(self) -> dict[str, Any]:
        ordered = sorted(
            self.detections,
            key=lambda item: (
                item.distance_m if item.distance_m is not None else 999.0,
                item.object_id,
            ),
        )
        return {
            "schema": PERCEPTION_INVENTORY_SCHEMA,
            "topic": PERCEPTION_INVENTORY_TOPIC,
            "scenario": self.scenario,
            "mode": self.mode,
            "source": self.source,
            "updated_at": self.updated_at,
            "available": self.available,
            "requires_real_perception_replacement": (
                self.requires_real_perception_replacement
            ),
            "detection_count": len(ordered),
            "detections": [item.to_dict() for item in ordered],
            "summary": self.summary(),
        }

    def to_json(self, *, sort_keys: bool = True) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=sort_keys)


def empty_inventory(
    updated_at: str, *, source: str = "perception_bridge"
) -> dict[str, Any]:
    """Inventario vacio pero bien formado (arranque/sin frame)."""

    return PerceptionInventory(
        detections=(),
        updated_at=updated_at,
        mode="warming_up",
        source=source,
        available=False,
    ).to_dict()
