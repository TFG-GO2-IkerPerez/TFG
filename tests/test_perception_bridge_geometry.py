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
from perception_bridge.inventory import build_mixed_inventory
from perception_bridge.localization import (
    build_approach_goal,
    median_depth_in_bbox,
    project_pixel_to_camera,
    rotate_and_translate_point,
)
from perception_bridge.tracking import LocalizedObjectRegistry
from perception_bridge.yolo26_perception_node import inventory_payload_with_freshness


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


def test_registry_association_is_independent_of_detector_order() -> None:
    registry = LocalizedObjectRegistry(merge_distance_m=0.35, retention_s=10.0)
    registry.update([_observation(0.0), _observation(0.3)], now_s=0.0)

    updated = registry.update([_observation(0.15), _observation(0.0)], now_s=1.0)

    positions_by_id = {item.object_id: item.x_m for item in updated}
    assert positions_by_id == {"ball_blue_1": 0.0, "ball_blue_2": 0.15}


def test_registry_caps_tracks_without_replacing_current_matches() -> None:
    registry = LocalizedObjectRegistry(
        merge_distance_m=0.2,
        retention_s=10.0,
        max_tracks=2,
    )
    registry.update([_observation(0.0), _observation(1.0)], now_s=0.0)

    updated = registry.update(
        [_observation(0.05), _observation(1.05), _observation(2.0)],
        now_s=1.0,
    )

    positions_by_id = {item.object_id: item.x_m for item in updated}
    assert positions_by_id == {"ball_blue_1": 0.05, "ball_blue_2": 1.05}


def test_registry_requires_consecutive_spatially_stable_observations() -> None:
    registry = LocalizedObjectRegistry(
        merge_distance_m=0.35,
        retention_s=10.0,
        min_consecutive_valid_observations=4,
        min_observation_span_s=0.4,
        max_position_spread_m=0.05,
        min_track_confidence=0.55,
    )

    for now_s, x_m in ((0.0, 1.0), (0.15, 1.01), (0.30, 0.99)):
        item = registry.update([_observation(x_m)], now_s=now_s)[0]
        assert item.validated is True
        assert item.temporal_stable is False
        assert item.motion_target_ready is False
        assert item.spatial_validation()["status"] == "temporally_unstable"

    item = registry.update([_observation(1.0)], now_s=0.45)[0]
    assert item.temporal_stable is True
    assert item.motion_target_ready is True
    assert item.consecutive_valid_observations == 4
    assert item.observation_span_s == pytest.approx(0.45)
    assert item.position_spread_m == pytest.approx(0.02)


def test_registry_resets_temporal_evidence_after_jump_or_missed_frame() -> None:
    registry = LocalizedObjectRegistry(
        merge_distance_m=0.35,
        retention_s=10.0,
        min_consecutive_valid_observations=3,
        min_observation_span_s=0.2,
        max_position_spread_m=0.05,
    )
    registry.update([_observation(1.0)], now_s=0.0)
    registry.update([_observation(1.01)], now_s=0.1)

    jumped = registry.update([_observation(1.2)], now_s=0.2)[0]
    assert jumped.consecutive_valid_observations == 1
    assert jumped.motion_target_ready is False

    registry.update([], now_s=0.3)
    after_gap = registry.update([_observation(1.2)], now_s=0.4)[0]
    assert after_gap.consecutive_valid_observations == 1
    assert after_gap.motion_target_ready is False


def test_retained_track_serializes_its_own_capture_age_and_stale_state() -> None:
    registry = LocalizedObjectRegistry(retention_s=300.0)
    captured_at = "2026-07-13T10:00:00+00:00"
    registry.update([_observation(1.0)], now_s=100.0, captured_at=captured_at)
    current = registry.freshness_by_object_id(
        now_s=100.0, current_cycle=registry.update_cycle
    )["ball_blue_1"]
    assert current["captured_at"] == captured_at
    assert current["last_seen_age_s"] == 0.0
    assert current["observed_in_current_frame"] is True
    assert current["stale"] is False

    retained = registry.snapshot(now_s=105.0)

    inventory = build_mixed_inventory(
        retained,
        [Detection2D("bottle", 0.8, BoundingBox2D(20, 0, 30, 30), color="green")],
        updated_at="2026-07-13T10:00:05+00:00",
    )
    payload = inventory_payload_with_freshness(
        inventory,
        tracked_freshness=registry.freshness_by_object_id(
            now_s=105.0, current_cycle=None
        ),
        captured_at="2026-07-13T10:00:05+00:00",
    )
    detections = {item["object_id"]: item for item in payload["detections"]}

    tracked = detections["ball_blue_1"]
    assert tracked["captured_at"] == captured_at
    assert tracked["last_seen_at"] == captured_at
    assert tracked["last_seen_age_s"] == 5.0
    assert tracked["observed_in_current_frame"] is False
    assert tracked["stale"] is True
    assert tracked["validated"] is False
    assert tracked["motion_target_ready"] is False
    assert tracked["spatial_validation"]["status"] == "stale"
    assert payload["summary"]["validated_count"] == 0
    assert payload["summary"]["motion_ready_count"] == 0

    current_2d = detections["bottle_green_2d_1"]
    assert current_2d["captured_at"] == "2026-07-13T10:00:05+00:00"
    assert current_2d["last_seen_age_s"] == 0.0
    assert current_2d["observed_in_current_frame"] is True
    assert current_2d["stale"] is False
