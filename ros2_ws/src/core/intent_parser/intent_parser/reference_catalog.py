from __future__ import annotations


# Geometria semantica compartida por el parser y la simulacion. Las placas de
# marcador son metas de suelo atravesables; los obstaculos fisicos se definen
# por separado en mock_hw.sim_catalog.
REFERENCE_STATION_POSES: dict[str, tuple[float, float, float]] = {
    "inspection_station": (1.20, 2.05, 0.0),
    "pickup_station": (-1.20, 0.80, 90.0),
    "charging_station": (-1.85, -0.90, 0.0),
    "safe_zone": (0.0, 0.0, 0.0),
    "hazard_dump": (1.75, -1.30, 0.0),
    "obstacle_labyrinth": (-1.95, -1.55, 0.0),
    "checkpoint_32": (-0.55, 1.25, 45.0),
    "yellow_target": (2.15, 1.15, 0.0),
}


REFERENCE_OBJECT_APPROACH_POSES: dict[tuple[str, str], tuple[float, float, float]] = {
    ("green", "bottle"): (-0.75, -0.68, -90.0),
    # Aproximacion desde el norte para empujar hacia el sur. El carril queda
    # fuera de los retornos a SAFE y de las instalaciones fisicas.
    ("orange", "ball"): (0.00, -0.25, -90.0),
    ("blue", "box"): (1.02, 0.05, -12.0),
    ("red", "button"): (1.26, 1.40, 48.0),
}


def station_pose(name: str) -> dict[str, float]:
    x_m, y_m, yaw_deg = REFERENCE_STATION_POSES[name]
    return {"x_m": x_m, "y_m": y_m, "yaw_deg": yaw_deg}


def object_approach_pose(color: str, object_class: str) -> dict[str, float]:
    x_m, y_m, yaw_deg = REFERENCE_OBJECT_APPROACH_POSES[(color, object_class)]
    return {"x_m": x_m, "y_m": y_m, "yaw_deg": yaw_deg}
