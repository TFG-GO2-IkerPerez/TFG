"""perception_bridge: contrato y backends de percepcion sim-to-real.

Importable sin ROS ni Ultralytics. Expone los contratos, el ensamblado de
inventario y la maquina de readiness/health. El backend YOLO26 real y el nodo
ROS importan sus dependencias pesadas de forma perezosa.
"""

from __future__ import annotations

from .contracts import (
    PERCEPTION_INVENTORY_SCHEMA,
    PERCEPTION_INVENTORY_TOPIC,
    BoundingBox2D,
    CameraIntrinsics,
    Detection2D,
    LocalizedObservation,
    PerceivedObject,
    PerceptionInventory,
    affordances_for_class,
    is_spatially_validated_source,
    spatial_validation_modality,
)
from .inventory import (
    build_2d_inventory,
    build_localized_inventory,
    build_mixed_inventory,
)
from .lidar_fusion import (
    LidarAssociation,
    LaserScanView,
    associate_bbox_with_scan,
    camera_bearing_rad,
)
from .readiness import (
    PerceptionInputs,
    PerceptionState,
    ReadinessResult,
    evaluate_readiness,
)
from .health import build_health_snapshot

__all__ = [
    "PERCEPTION_INVENTORY_SCHEMA",
    "PERCEPTION_INVENTORY_TOPIC",
    "BoundingBox2D",
    "CameraIntrinsics",
    "Detection2D",
    "LocalizedObservation",
    "PerceivedObject",
    "PerceptionInventory",
    "affordances_for_class",
    "is_spatially_validated_source",
    "spatial_validation_modality",
    "build_2d_inventory",
    "build_localized_inventory",
    "build_mixed_inventory",
    "LidarAssociation",
    "LaserScanView",
    "associate_bbox_with_scan",
    "camera_bearing_rad",
    "PerceptionInputs",
    "PerceptionState",
    "ReadinessResult",
    "evaluate_readiness",
    "build_health_snapshot",
]
