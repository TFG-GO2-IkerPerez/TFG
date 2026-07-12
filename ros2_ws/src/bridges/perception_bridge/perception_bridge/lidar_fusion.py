"""Conservative camera-to-LaserScan association for 2D object localization.

The module is ROS-independent so geometry and rejection thresholds are fully
testable. It never invents height: a successful association contains only a
horizontal bearing and range in the LaserScan frame.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from .contracts import BoundingBox2D, CameraIntrinsics


DEFAULT_MIN_WINDOW_RAD = math.radians(1.0)
DEFAULT_MAX_WINDOW_RAD = math.radians(6.0)


def normalize_angle_rad(value: float) -> float:
    return math.atan2(math.sin(value), math.cos(value))


def angular_distance_rad(first: float, second: float) -> float:
    return abs(normalize_angle_rad(first - second))


def sensor_timestamps_synchronized(
    image_stamp_s: float | None,
    scan_stamp_s: float | None,
    *,
    max_delta_s: float,
) -> bool:
    """Return whether image and scan timestamps are safe to associate."""

    if max_delta_s < 0.0 or not math.isfinite(max_delta_s):
        raise ValueError("max sensor timestamp delta must be finite and non-negative")
    if image_stamp_s is None or scan_stamp_s is None:
        return False
    if not math.isfinite(image_stamp_s) or not math.isfinite(scan_stamp_s):
        return False
    return abs(image_stamp_s - scan_stamp_s) <= max_delta_s


@dataclass(frozen=True)
class LaserScanView:
    ranges_m: tuple[float, ...]
    angle_min_rad: float
    angle_increment_rad: float
    range_min_m: float
    range_max_m: float
    frame_id: str

    def __post_init__(self) -> None:
        if not self.ranges_m:
            raise ValueError("LaserScanView requires at least one range")
        if not math.isfinite(self.angle_increment_rad) or math.isclose(
            self.angle_increment_rad, 0.0
        ):
            raise ValueError("LaserScan angle increment must be finite and non-zero")
        if self.range_min_m < 0.0 or self.range_max_m <= self.range_min_m:
            raise ValueError("LaserScan range limits are invalid")
        if not all(
            math.isfinite(value)
            for value in (
                self.angle_min_rad,
                self.range_min_m,
                self.range_max_m,
            )
        ):
            raise ValueError("LaserScan geometry must be finite")
        if not self.frame_id.strip():
            raise ValueError("LaserScan frame_id is required")

    def angle_at(self, index: int) -> float:
        return self.angle_min_rad + index * self.angle_increment_rad


@dataclass(frozen=True)
class LidarAssociation:
    distance_m: float
    bearing_rad: float
    support_samples: int
    median_absolute_deviation_m: float


def camera_bearing_rad(u: float, intrinsics: CameraIntrinsics) -> float:
    """Return left-positive horizontal bearing from a camera pixel."""

    if not intrinsics.is_valid():
        raise ValueError("camera intrinsics are invalid")
    # Optical image x grows to the right, while ROS planar yaw grows to the left.
    return -math.atan2(float(u) - intrinsics.cx, intrinsics.fx)


def _bbox_scan_window(
    bbox: BoundingBox2D,
    intrinsics: CameraIntrinsics,
    *,
    min_window_rad: float,
    max_window_rad: float,
) -> tuple[float, float]:
    center_u, _ = bbox.center
    center = camera_bearing_rad(center_u, intrinsics)
    edge_bearings = (
        camera_bearing_rad(bbox.x_min, intrinsics),
        camera_bearing_rad(bbox.x_max, intrinsics),
    )
    half_width = max(angular_distance_rad(value, center) for value in edge_bearings)
    return center, max(min_window_rad, min(max_window_rad, half_width))


def _cluster_samples_by_range(
    samples: list[tuple[float, float]], *, max_gap_m: float
) -> list[list[tuple[float, float]]]:
    """Group angular samples into one-dimensional range surfaces."""

    clusters: list[list[tuple[float, float]]] = []
    for sample in sorted(samples, key=lambda item: item[1]):
        if not clusters or sample[1] - clusters[-1][-1][1] > max_gap_m:
            clusters.append([sample])
        else:
            clusters[-1].append(sample)
    return clusters


def associate_bbox_with_scan(
    bbox: BoundingBox2D,
    intrinsics: CameraIntrinsics,
    scan: LaserScanView,
    *,
    camera_to_scan_yaw_rad: float = 0.0,
    min_window_rad: float = DEFAULT_MIN_WINDOW_RAD,
    max_window_rad: float = DEFAULT_MAX_WINDOW_RAD,
    min_samples: int = 3,
    max_mad_m: float = 0.25,
) -> LidarAssociation | None:
    """Associate a visual box with robust planar range evidence.

    Invalid, sparse or geometrically mixed windows return ``None``. This keeps
    vision-only detections informative but non-navigable.
    """

    if min_samples <= 0:
        raise ValueError("min_samples must be positive")
    if min_window_rad <= 0.0 or max_window_rad < min_window_rad:
        raise ValueError("scan association window is invalid")
    if max_mad_m < 0.0:
        raise ValueError("max_mad_m must not be negative")

    camera_bearing, half_window = _bbox_scan_window(
        bbox,
        intrinsics,
        min_window_rad=min_window_rad,
        max_window_rad=max_window_rad,
    )
    scan_bearing = normalize_angle_rad(camera_bearing + camera_to_scan_yaw_rad)
    samples = [
        (angular_distance_rad(scan.angle_at(index), scan_bearing), float(distance))
        for index, distance in enumerate(scan.ranges_m)
        if angular_distance_rad(scan.angle_at(index), scan_bearing) <= half_window
        and math.isfinite(distance)
        and scan.range_min_m <= distance <= scan.range_max_m
    ]
    if len(samples) < min_samples:
        return None

    candidates: list[tuple[list[tuple[float, float]], float, float]] = []
    central_limit_rad = min_window_rad + abs(scan.angle_increment_rad) / 2.0
    for cluster in _cluster_samples_by_range(samples, max_gap_m=max(0.05, max_mad_m)):
        if len(cluster) < min_samples:
            continue
        distances = [distance for _offset, distance in cluster]
        median = float(statistics.median(distances))
        mad = float(statistics.median(abs(value - median) for value in distances))
        if (
            mad <= max_mad_m
            and min(offset for offset, _distance in cluster) <= central_limit_rad
        ):
            candidates.append((cluster, median, mad))

    # Two range surfaces crossing the central visual ray are ambiguous. Picking
    # either would turn a 2D coincidence into a false navigation target.
    if len(candidates) != 1:
        return None
    cluster, median, mad = candidates[0]
    return LidarAssociation(
        distance_m=median,
        bearing_rad=scan_bearing,
        support_samples=len(cluster),
        median_absolute_deviation_m=mad,
    )
