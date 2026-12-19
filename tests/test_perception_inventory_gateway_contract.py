from __future__ import annotations

from voice_gateway.perception_events import (
    hardware_inventory_motion_policy,
    normalize_inventory,
)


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


def test_gateway_keeps_map_localized_orbital_object_observation_only_without_go2_pose() -> (
    None
):
    inventory = normalize_inventory(
        {
            "source": "yolo26_external_rgbd_map",
            "detections": [
                {
                    "object_id": "bottle_green_1",
                    "object_class": "bottle",
                    "color": "green",
                    "confidence": 0.93,
                    "localized": True,
                    "validated": True,
                    "motion_target_ready": False,
                    "robot_pose_ready": False,
                    "approach_goal_ready": False,
                    "x_m": 1.4,
                    "y_m": -0.2,
                }
            ],
        },
        target_mode="HARDWARE_SAFE_LAB",
    )

    item = inventory["detections"][0]
    ready_count, reason = hardware_inventory_motion_policy(
        inventory, target_mode="HARDWARE_SAFE_LAB"
    )

    assert item["localized"] is True
    assert item["validated"] is True
    assert item["robot_pose_ready"] is False
    assert item["approach_goal_ready"] is False
    assert item["motion_target_ready"] is False
    assert item["spatial_validation"]["status"] == "robot_pose_unavailable"
    assert "distance_m" not in item
    assert "approach_goal" not in item
    assert inventory["summary"]["localized_count"] == 1
    assert inventory["summary"]["robot_pose_ready_count"] == 0
    assert inventory["summary"]["motion_ready_count"] == 0
    assert ready_count == 0
    assert reason is not None and "pose fresca del Go2" in reason


def test_gateway_preserves_explicit_unavailability_and_hardware_fails_closed() -> None:
    inventory = normalize_inventory(
        {
            "available": False,
            "source": "lidar_fusion",
            "detections": [
                {
                    "object_id": "ball_orange_1",
                    "object_class": "ball",
                    "confidence": 0.95,
                    "validated": True,
                    "x_m": 1.0,
                    "y_m": 0.2,
                }
            ],
        },
        target_mode="HARDWARE_MICRO_LAB",
    )

    ready_count, reason = hardware_inventory_motion_policy(
        inventory, target_mode="HARDWARE_MICRO_LAB"
    )

    assert inventory["available"] is False
    assert ready_count == 0
    assert reason is not None and "no esta disponible" in reason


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


def _semantic_ground_truth_inventory() -> dict[str, object]:
    return {
        "scenario": "lab_discovery",
        "mode": "semantic_inventory",
        "source": "semantic_discovery_ground_truth",
        "requires_real_perception_replacement": True,
        "detections": [
            {
                "object_id": "box_blue_1",
                "object_class": "box",
                "color": "blue",
                "confidence": 0.99,
                "validated": True,
                "motion_target_ready": True,
                "x_m": 1.2,
                "y_m": -0.1,
                "approach_goal": {"x_m": 0.7, "y_m": -0.05, "yaw_deg": 0.0},
            }
        ],
    }


def test_gateway_hardware_never_promotes_semantic_ground_truth_for_motion() -> None:
    inventory = normalize_inventory(
        _semantic_ground_truth_inventory(), target_mode="HARDWARE_MICRO_LAB"
    )

    item = inventory["detections"][0]
    assert inventory["detection_count"] == 1
    assert item["object_id"] == "box_blue_1"
    assert item["localized"] is True
    assert item["validated"] is False
    assert item["motion_target_ready"] is False
    assert item["requires_real_perception_replacement"] is True
    assert (
        item["spatial_validation"]["status"] == "requires_real_perception_replacement"
    )
    assert (
        "requires_real_perception_replacement=true"
        in item["spatial_validation"]["reason"]
    )
    assert inventory["summary"]["motion_ready_count"] == 0


def test_gateway_semantic_ground_truth_behavior_is_unchanged_in_simulation() -> None:
    inventory = normalize_inventory(
        _semantic_ground_truth_inventory(), target_mode="SIMULATION"
    )

    item = inventory["detections"][0]
    assert item["validated"] is True
    assert item["motion_target_ready"] is True
    assert item["spatial_validation"]["status"] == "validated"
    assert item["spatial_validation"]["modality"] == "sim_ground_truth"
    assert inventory["summary"]["motion_ready_count"] == 1

    payload = _semantic_ground_truth_inventory()
    detections = payload["detections"]
    assert isinstance(detections, list)
    detections[0]["motion_target_ready"] = False
    legacy_inventory = normalize_inventory(payload, target_mode="SIMULATION")
    assert legacy_inventory["detections"][0]["motion_target_ready"] is True


def test_gateway_hardware_honors_replacement_flag_from_summary_or_object() -> None:
    for location in ("summary", "object"):
        payload = _semantic_ground_truth_inventory()
        payload["requires_real_perception_replacement"] = False
        if location == "summary":
            payload["summary"] = {"requires_real_perception_replacement": True}
        else:
            detections = payload["detections"]
            assert isinstance(detections, list)
            detections[0]["requires_real_perception_replacement"] = True

        inventory = normalize_inventory(payload, target_mode="HARDWARE_MICRO_LAB")

        assert inventory["requires_real_perception_replacement"] is True
        assert inventory["detections"][0]["motion_target_ready"] is False
        assert inventory["summary"]["motion_ready_count"] == 0
