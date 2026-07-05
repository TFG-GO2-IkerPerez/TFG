"""Geometria pura para proyectar detecciones depth y construir approach goals."""

from __future__ import annotations

import math
from typing import Any

from .contracts import BoundingBox2D, CameraIntrinsics


def median_depth_in_bbox(
    depth_m: Any,
    bbox: BoundingBox2D,
    *,
    min_depth_m: float = 0.15,
    max_depth_m: float = 8.0,
) -> float | None:
    import numpy as np

    height, width = depth_m.shape[:2]
    x1 = max(0, min(width - 1, int(round(bbox.x_min))))
    x2 = max(x1 + 1, min(width, int(round(bbox.x_max))))
    y1 = max(0, min(height - 1, int(round(bbox.y_min))))
    y2 = max(y1 + 1, min(height, int(round(bbox.y_max))))
    inset_x = int((x2 - x1) * 0.25)
    inset_y = int((y2 - y1) * 0.25)
    values = depth_m[
        y1 + inset_y : y2 - inset_y or y2,
        x1 + inset_x : x2 - inset_x or x2,
    ].reshape(-1)
    valid = values[
        np.isfinite(values) & (values >= min_depth_m) & (values <= max_depth_m)
    ]
    if valid.size < 4:
        return None
    return float(np.median(valid))


def project_pixel_to_camera(
    u: float, v: float, depth_m: float, intrinsics: CameraIntrinsics
) -> tuple[float, float, float]:
    if not intrinsics.is_valid() or depth_m <= 0.0:
        raise ValueError("Intrinsecos o profundidad invalidos.")
    x = (u - intrinsics.cx) * depth_m / intrinsics.fx
    y = (v - intrinsics.cy) * depth_m / intrinsics.fy
    return x, y, depth_m


def rotate_and_translate_point(
    point: tuple[float, float, float],
    translation: tuple[float, float, float],
    quaternion_xyzw: tuple[float, float, float, float],
) -> tuple[float, float, float]:
    px, py, pz = point
    qx, qy, qz, qw = quaternion_xyzw
    # Matriz de rotacion normalizada derivada del cuaternion.
    norm = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    if norm <= 1e-9:
        raise ValueError("Cuaternion TF invalido.")
    qx, qy, qz, qw = (value / norm for value in (qx, qy, qz, qw))
    xx, yy, zz = qx * qx, qy * qy, qz * qz
    xy, xz, yz = qx * qy, qx * qz, qy * qz
    wx, wy, wz = qw * qx, qw * qy, qw * qz
    rx = (1 - 2 * (yy + zz)) * px + 2 * (xy - wz) * py + 2 * (xz + wy) * pz
    ry = 2 * (xy + wz) * px + (1 - 2 * (xx + zz)) * py + 2 * (yz - wx) * pz
    rz = 2 * (xz - wy) * px + 2 * (yz + wx) * py + (1 - 2 * (xx + yy)) * pz
    return rx + translation[0], ry + translation[1], rz + translation[2]


def quaternion_yaw_deg(quaternion_xyzw: tuple[float, float, float, float]) -> float:
    qx, qy, qz, qw = quaternion_xyzw
    return math.degrees(
        math.atan2(2.0 * (qw * qz + qx * qy), 1.0 - 2.0 * (qy * qy + qz * qz))
    )


def build_approach_goal(
    robot_x: float,
    robot_y: float,
    object_x: float,
    object_y: float,
    *,
    stand_off_m: float = 0.55,
) -> dict[str, float]:
    dx = object_x - robot_x
    dy = object_y - robot_y
    distance = math.hypot(dx, dy)
    if distance <= 1e-6:
        raise ValueError("Robot y objeto ocupan la misma posicion.")
    travel = max(0.0, distance - stand_off_m)
    return {
        "x_m": robot_x + dx / distance * travel,
        "y_m": robot_y + dy / distance * travel,
        "yaw_deg": math.degrees(math.atan2(dy, dx)),
    }
