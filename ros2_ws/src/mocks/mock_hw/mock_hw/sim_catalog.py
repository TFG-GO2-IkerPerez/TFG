from __future__ import annotations

from copy import deepcopy
from typing import Any


GEOFENCE_POLYGON: tuple[tuple[float, float], ...] = (
    (-2.7, -2.25),
    (2.75, -2.25),
    (2.75, 2.85),
    (-2.7, 2.85),
)

GEOFENCE_BOUNDS = {
    "min_x": min(point[0] for point in GEOFENCE_POLYGON),
    "max_x": max(point[0] for point in GEOFENCE_POLYGON),
    "min_y": min(point[1] for point in GEOFENCE_POLYGON),
    "max_y": max(point[1] for point in GEOFENCE_POLYGON),
}

STATIONS: dict[str, dict[str, Any]] = {
    "inspection_station": {
        "label": "Estacion 23 - Inspeccion critica",
        "zone_type": "inspection",
        "x_m": 1.0,
        "y_m": 2.0,
        "yaw_deg": 0.0,
        "marker_id": "23",
        "color": (0.0, 0.78, 0.9),
    },
    "pickup_station": {
        "label": "Muestra A1 - Recogida mock",
        "zone_type": "pickup",
        "x_m": -0.4,
        "y_m": 1.2,
        "yaw_deg": 90.0,
        "marker_id": "1",
        "color": (0.96, 0.72, 0.1),
    },
    "charging_station": {
        "label": "Zona de Carga Bateria",
        "zone_type": "charging",
        "x_m": -1.5,
        "y_m": -1.2,
        "yaw_deg": 180.0,
        "marker_id": "7",
        "color": (0.12, 0.8, 0.4),
    },
    "safe_zone": {
        "label": "Zona Segura / Inicio",
        "zone_type": "safe",
        "x_m": -2.0,
        "y_m": -0.5,
        "yaw_deg": 0.0,
        "color": (0.25, 0.55, 1.0),
    },
    "hazard_dump": {
        "label": "Vertido HAZ-5 - Material peligroso",
        "zone_type": "hazard",
        "x_m": 1.85,
        "y_m": -1.35,
        "yaw_deg": 180.0,
        "marker_id": "5",
        "color": (0.92, 0.14, 0.12),
    },
    "obstacle_labyrinth": {
        "label": "Laberinto - Obstaculos estaticos",
        "zone_type": "obstacle_course",
        "x_m": 0.25,
        "y_m": -1.55,
        "yaw_deg": 90.0,
        "marker_id": "31",
        "color": (0.62, 0.35, 0.95),
    },
    "checkpoint_32": {
        "label": "Punto 32 - Checkpoint conocido",
        "zone_type": "known_checkpoint",
        "x_m": -1.05,
        "y_m": 2.15,
        "yaw_deg": 45.0,
        "marker_id": "32",
        "color": (0.35, 0.55, 1.0),
    },
    "yellow_target": {
        "label": "Objetivo amarillo - busqueda visual mock",
        "zone_type": "visual_target",
        "x_m": 1.55,
        "y_m": 0.95,
        "yaw_deg": 90.0,
        "marker_id": "40",
        "color": (1.0, 0.88, 0.02),
    },
}

MARKER_GOALS: dict[str, dict[str, Any]] = {
    "23": {"x_m": 1.0, "y_m": 1.55, "yaw_deg": 90.0, "marker_id": "23"},
    "1": {"x_m": -0.4, "y_m": 0.85, "yaw_deg": 90.0, "marker_id": "1"},
    "5": {"x_m": 1.55, "y_m": -1.25, "yaw_deg": 180.0, "marker_id": "5"},
    "32": {"x_m": -1.05, "y_m": 1.85, "yaw_deg": 45.0, "marker_id": "32"},
    "40": {"x_m": 1.34, "y_m": 0.84, "yaw_deg": 90.0, "marker_id": "40"},
}

ROUTES: dict[str, list[dict[str, Any]]] = {
    "inspection": [
        deepcopy(STATIONS["inspection_station"]),
        deepcopy(STATIONS["pickup_station"]),
        deepcopy(STATIONS["charging_station"]),
        deepcopy(STATIONS["safe_zone"]),
    ],
    "safety": [
        deepcopy(STATIONS["charging_station"]),
        deepcopy(STATIONS["inspection_station"]),
        deepcopy(STATIONS["safe_zone"]),
    ],
    "hazardous": [
        deepcopy(STATIONS["inspection_station"]),
        deepcopy(STATIONS["hazard_dump"]),
        deepcopy(STATIONS["obstacle_labyrinth"]),
        deepcopy(STATIONS["safe_zone"]),
    ],
    "exploration": [
        deepcopy(STATIONS["checkpoint_32"]),
        deepcopy(STATIONS["yellow_target"]),
        deepcopy(STATIONS["hazard_dump"]),
        deepcopy(STATIONS["obstacle_labyrinth"]),
        deepcopy(STATIONS["safe_zone"]),
    ],
}

SEMANTIC_OBSTACLES: list[dict[str, Any]] = [
    {
        "label": "Columna estrecha A",
        "x_m": 0.35,
        "y_m": -0.35,
        "sx": 0.18,
        "sy": 0.18,
        "color": (0.72, 0.76, 0.78),
    },
    {
        "label": "Columna estrecha B",
        "x_m": 0.85,
        "y_m": -0.35,
        "sx": 0.18,
        "sy": 0.18,
        "color": (0.72, 0.76, 0.78),
    },
    {
        "label": "Esquina ciega",
        "x_m": 0.55,
        "y_m": -1.02,
        "sx": 0.88,
        "sy": 0.12,
        "color": (0.44, 0.47, 0.5),
    },
    {
        "label": "Pasillo estrecho",
        "x_m": -0.15,
        "y_m": -1.65,
        "sx": 1.12,
        "sy": 0.12,
        "color": (0.44, 0.47, 0.5),
    },
    {
        "label": "Objetivo bloqueado para recovery",
        "x_m": 2.22,
        "y_m": 0.58,
        "sx": 0.42,
        "sy": 0.42,
        "color": (0.92, 0.18, 0.18),
    },
    {
        "label": "Caja baja izquierda",
        "x_m": -1.45,
        "y_m": 0.85,
        "sx": 0.34,
        "sy": 0.42,
        "color": (0.5, 0.36, 0.22),
    },
    {
        "label": "Paso en S",
        "x_m": 1.35,
        "y_m": -0.55,
        "sx": 0.18,
        "sy": 0.92,
        "color": (0.36, 0.4, 0.44),
    },
]


def point_inside_geofence(x_m: float, y_m: float) -> bool:
    inside = False
    points = GEOFENCE_POLYGON
    j = len(points) - 1
    for i, (xi, yi) in enumerate(points):
        xj, yj = points[j]
        if ((yi > y_m) != (yj > y_m)) and (
            x_m < (xj - xi) * (y_m - yi) / ((yj - yi) or 1e-9) + xi
        ):
            inside = not inside
        j = i
    return inside
