from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pytest
from perception_bridge.color_classifier import estimate_color_bgr
from perception_bridge.contracts import (
    BoundingBox2D,
    CameraIntrinsics,
    Detection2D,
    LocalizedObservation,
)
from perception_bridge.image_conversion import (
    color_image_to_bgr,
    depth_image_to_meters,
)
from perception_bridge.localization import (
    build_approach_goal,
    median_depth_in_bbox,
    project_pixel_to_camera,
    rotate_and_translate_point,
)
from perception_bridge.tracking import LocalizedObjectRegistry


@dataclass
class _Image:
    width: int
    height: int
    encoding: str
    step: int
    data: bytes


def test_rgb_and_depth_messages_are_decoded_without_cv_bridge() -> None:
    rgb = np.array([[[255, 0, 0], [0, 255, 0]]], dtype=np.uint8)
    bgr = color_image_to_bgr(_Image(2, 1, "rgb8", 6, rgb.tobytes()))
    assert bgr.tolist() == [[[0, 0, 255], [0, 255, 0]]]

    millimeters = np.array([[1000, 2500]], dtype=np.uint16)
    depth = depth_image_to_meters(_Image(2, 1, "16UC1", 4, millimeters.tobytes()))
    assert depth.shape == (1, 2)
    assert depth[0].tolist() == pytest.approx([1.0, 2.5])


def test_color_estimation_and_depth_projection() -> None:
    image = np.zeros((20, 20, 3), dtype=np.uint8)
    image[2:18, 2:18] = (0, 140, 255)
    bbox = BoundingBox2D(2, 2, 18, 18)
    assert estimate_color_bgr(image, bbox) == "orange"

    depth = np.full((20, 20), 2.0, dtype=np.float32)
    assert median_depth_in_bbox(depth, bbox) == pytest.approx(2.0)
    intrinsics = CameraIntrinsics(100, 100, 10, 10, 20, 20)
    assert project_pixel_to_camera(10, 10, 2.0, intrinsics) == (0.0, 0.0, 2.0)


def test_transform_and_standoff_goal() -> None:
    point = rotate_and_translate_point(
        (1.0, 0.0, 0.0), (2.0, 3.0, 0.0), (0.0, 0.0, 0.0, 1.0)
    )
    assert point == pytest.approx((3.0, 3.0, 0.0))
    goal = build_approach_goal(0.0, 0.0, 2.0, 0.0, stand_off_m=0.5)
    assert goal == pytest.approx({"x_m": 1.5, "y_m": 0.0, "yaw_deg": 0.0})


def _observation(x: float, *, color: str = "blue") -> LocalizedObservation:
    return LocalizedObservation(
        Detection2D("ball", 0.9, BoundingBox2D(0, 0, 10, 10), color=color),
        x_m=x,
        y_m=0.0,
        distance_m=x,
        bearing_deg=0.0,
        frame_id="map",
        source="depth_tf",
        approach_goal={"x_m": x - 0.5, "y_m": 0.0, "yaw_deg": 0.0},
    )


def test_registry_keeps_stable_ids_and_marks_duplicates() -> None:
    registry = LocalizedObjectRegistry(merge_distance_m=0.3, retention_s=10.0)
    first = registry.update([_observation(1.0)], now_s=0.0)
    assert first[0].object_id == "ball_blue_1"
    second = registry.update([_observation(1.1), _observation(2.0)], now_s=1.0)
    assert [item.object_id for item in second] == ["ball_blue_1", "ball_blue_2"]
    assert all(item.validated and item.ambiguous for item in second)
    assert registry.snapshot(now_s=12.0) == ()
