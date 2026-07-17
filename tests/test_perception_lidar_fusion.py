from __future__ import annotations

import math

import pytest

import perception_bridge
from perception_bridge.contracts import (
    BoundingBox2D,
    CameraIntrinsics,
    spatial_validation_modality,
)
from perception_bridge.lidar_fusion import (
    LaserScanView,
    associate_bbox_with_scan,
    camera_bearing_rad,
    sensor_timestamps_synchronized,
)


def _intrinsics() -> CameraIntrinsics:
    return CameraIntrinsics(
        fx=320.0, fy=320.0, cx=320.0, cy=240.0, width=640, height=480
    )


def _scan(ranges: list[float]) -> LaserScanView:
    return LaserScanView(
        ranges_m=tuple(ranges),
        angle_min_rad=-math.pi,
        angle_increment_rad=math.radians(1.0),
        range_min_m=0.1,
        range_max_m=8.0,
        frame_id="laser",
    )


def _ranges(default: float = math.inf) -> list[float]:
    return [default] * 361


def _set_window(ranges: list[float], center_deg: int, values: list[float]) -> None:
    center = 180 + center_deg
    start = center - len(values) // 2
    ranges[start : start + len(values)] = values


def test_centered_bbox_uses_robust_scan_median() -> None:
    ranges = _ranges()
    _set_window(ranges, 0, [1.18, 1.2, 5.0, 1.19, 1.21])

    association = associate_bbox_with_scan(
        BoundingBox2D(300, 180, 340, 300),
        _intrinsics(),
        _scan(ranges),
        min_samples=3,
    )

    assert association is not None
    assert association.distance_m == pytest.approx(1.195)
    assert math.degrees(association.bearing_rad) == pytest.approx(0.0)
    assert association.support_samples >= 3


def test_unique_center_range_cluster_wins_over_background_majority() -> None:
    ranges = _ranges()
    _set_window(ranges, 0, [4.0, 4.0, 1.19, 1.2, 1.21, 4.0, 4.0])

    association = associate_bbox_with_scan(
        BoundingBox2D(300, 180, 340, 300),
        _intrinsics(),
        _scan(ranges),
        min_samples=3,
    )

    assert association is not None
    assert association.distance_m == pytest.approx(1.2)
    assert association.support_samples == 3


def test_image_right_maps_to_negative_ros_bearing() -> None:
    bearing = camera_bearing_rad(400.0, _intrinsics())
    ranges = _ranges()
    center_deg = round(math.degrees(bearing))
    _set_window(ranges, center_deg, [1.5, 1.5, 1.52, 1.49, 1.51])

    association = associate_bbox_with_scan(
        BoundingBox2D(390, 180, 410, 300),
        _intrinsics(),
        _scan(ranges),
    )

    assert association is not None
    assert association.bearing_rad < 0.0
    assert association.distance_m == pytest.approx(1.5)


def test_calibrated_camera_to_scan_yaw_is_applied() -> None:
    ranges = _ranges()
    _set_window(ranges, 10, [2.0, 2.01, 2.0, 1.99, 2.0])

    association = associate_bbox_with_scan(
        BoundingBox2D(310, 180, 330, 300),
        _intrinsics(),
        _scan(ranges),
        camera_to_scan_yaw_rad=math.radians(10.0),
    )

    assert association is not None
    assert math.degrees(association.bearing_rad) == pytest.approx(10.0)


def test_sparse_or_mixed_scan_window_is_rejected() -> None:
    sparse = _ranges()
    _set_window(sparse, 0, [math.inf, 1.0, math.inf])
    assert (
        associate_bbox_with_scan(
            BoundingBox2D(310, 180, 330, 300),
            _intrinsics(),
            _scan(sparse),
            min_samples=3,
        )
        is None
    )

    ambiguous_center = _ranges()
    _set_window(
        ambiguous_center,
        0,
        [1.0, 1.0, 1.0, 4.0, 4.0, 4.0],
    )
    assert (
        associate_bbox_with_scan(
            BoundingBox2D(300, 180, 340, 300),
            _intrinsics(),
            _scan(ambiguous_center),
            min_window_rad=math.radians(2.0),
            min_samples=3,
        )
        is None
    )

    mixed = _ranges()
    _set_window(mixed, 0, [1.0, 1.0, 4.0, 4.0])
    assert (
        associate_bbox_with_scan(
            BoundingBox2D(310, 180, 330, 300),
            _intrinsics(),
            _scan(mixed),
            min_samples=4,
            max_mad_m=0.25,
        )
        is None
    )


def test_invalid_scan_and_thresholds_fail_closed() -> None:
    with pytest.raises(ValueError):
        LaserScanView((), -math.pi, 0.01, 0.1, 8.0, "laser")
    with pytest.raises(ValueError):
        associate_bbox_with_scan(
            BoundingBox2D(310, 180, 330, 300),
            _intrinsics(),
            _scan(_ranges(1.0)),
            min_samples=0,
        )


def test_camera_and_scan_must_be_timestamp_synchronized() -> None:
    assert sensor_timestamps_synchronized(10.0, 10.15, max_delta_s=0.2)
    assert not sensor_timestamps_synchronized(10.0, 10.25, max_delta_s=0.2)
    assert not sensor_timestamps_synchronized(None, 10.0, max_delta_s=0.2)
    assert not sensor_timestamps_synchronized(math.nan, 10.0, max_delta_s=0.2)
    with pytest.raises(ValueError):
        sensor_timestamps_synchronized(10.0, 10.0, max_delta_s=-0.1)


def test_lidar_fusion_source_is_an_explicit_spatial_validation_modality() -> None:
    assert spatial_validation_modality("yolo26_lidar_fusion") == "lidar"
    assert perception_bridge.LaserScanView is LaserScanView
    assert perception_bridge.associate_bbox_with_scan is associate_bbox_with_scan
