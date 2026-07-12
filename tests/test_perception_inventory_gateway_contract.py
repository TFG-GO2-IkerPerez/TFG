from __future__ import annotations

from voice_gateway.perception_events import normalize_inventory


def test_gateway_inventory_marks_lidar_fusion_as_motion_ready() -> None:
    inventory = normalize_inventory(
        {
            "source": "lidar_fusion",
            "detections": [
                {
                    "object_id": "ball_orange_1",
                    "object_class": "ball",
                    "color": "orange",
                    "confidence": 0.91,
                    "x_m": 1.0,
                    "y_m": 0.2,
                    "distance_m": 1.02,
                    "bearing_deg": 11.0,
                    "approach_goal": {"x_m": 0.6, "y_m": 0.1, "yaw_deg": 5.0},
                }
            ],
        }
    )

    item = inventory["detections"][0]
    assert item["validated"] is True
    assert item["motion_target_ready"] is True
    assert item["spatial_validation"]["status"] == "validated"
    assert item["spatial_validation"]["modality"] == "lidar"
    assert inventory["summary"]["motion_ready_count"] == 1


def test_gateway_inventory_keeps_untrusted_visual_pose_observable_only() -> None:
    inventory = normalize_inventory(
        {
            "source": "visual_pose_guess",
            "detections": [
                {
                    "object_id": "bottle_green_1",
                    "object_class": "bottle",
                    "color": "green",
                    "confidence": 0.93,
                    "validated": True,
                    "x_m": 1.4,
                    "y_m": -0.2,
                    "distance_m": 1.45,
                    "approach_goal": {"x_m": 0.9, "y_m": -0.1, "yaw_deg": -7.0},
                }
            ],
        }
    )

    item = inventory["detections"][0]
    assert item["localized"] is True
    assert item["validated"] is False
    assert item["motion_target_ready"] is False
    assert item["spatial_validation"]["status"] == "untrusted_spatial_source"
    assert inventory["summary"]["validated_count"] == 0
    assert inventory["summary"]["motion_ready_count"] == 0


def test_gateway_inventory_never_moves_to_2d_only_detection() -> None:
    inventory = normalize_inventory(
        {
            "source": "perception_bridge_2d",
            "detections": [
                {
                    "object_id": "cup_red_1",
                    "object_class": "cup",
                    "color": "red",
                    "confidence": 0.88,
                }
            ],
        }
    )

    item = inventory["detections"][0]
    assert item["localized"] is False
    assert item["validated"] is False
    assert item["motion_target_ready"] is False
    assert item["spatial_validation"]["status"] == "not_localized"
    assert inventory["summary"]["localized_count"] == 0


def test_gateway_inventory_preserves_object_freshness_and_blocks_stale_track() -> None:
    inventory = normalize_inventory(
        {
            "source": "yolo26_lidar_fusion",
            "updated_at": "2026-07-13T10:00:05+00:00",
            "detections": [
                {
                    "object_id": "ball_orange_1",
                    "object_class": "ball",
                    "confidence": 0.91,
                    "validated": True,
                    "x_m": 1.0,
                    "y_m": 0.2,
                    "captured_at": "2026-07-13T10:00:00+00:00",
                    "last_seen_at": "2026-07-13T10:00:00+00:00",
                    "last_seen_age_s": 5.0,
                    "observed_in_current_frame": False,
                    "stale": True,
                }
            ],
        }
    )

    item = inventory["detections"][0]
    assert item["captured_at"] == "2026-07-13T10:00:00+00:00"
    assert item["last_seen_age_s"] == 5.0
    assert item["observed_in_current_frame"] is False
    assert item["stale"] is True
    assert item["validated"] is False
    assert item["motion_target_ready"] is False
    assert inventory["summary"]["motion_ready_count"] == 0
