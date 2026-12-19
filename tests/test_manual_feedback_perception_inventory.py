from __future__ import annotations

import pytest

from mock_hw.environment_discovery import build_detection_inventory
from voice_gateway.perception_events import (
    PerceptionInventoryStore,
    normalize_inventory,
)


def _simulated_catalog_payload(
    *,
    x_m: float,
    y_m: float,
    yaw_deg: float = 0.0,
    observed: bool = True,
) -> dict[str, object]:
    return {
        "scenario": "lab_discovery",
        "source": "simulated_orbital_camera_ground_truth",
        "scan_origin": {"x_m": 0.0, "y_m": 0.0, "yaw_deg": yaw_deg},
        "available": True,
        "requires_real_perception_replacement": True,
        "detections": [
            {
                "object_id": "bottle_green",
                "label": "Botella verde",
                "natural_label": "Botella verde",
                "object_class": "bottle",
                "color": "green",
                "confidence": 0.98,
                "x_m": x_m,
                "y_m": y_m,
                "catalog_pose": {"x_m": 1.0, "y_m": 0.0},
                "approach_goal": {"x_m": 0.45, "y_m": 0.0, "yaw_deg": 0.0},
                "observed_in_current_frame": observed,
                "stale": not observed,
                "evidence": {
                    "kind": "simulation_catalog",
                    "camera": "external_orbital",
                    "detector": "catalog_ground_truth",
                    "yolo_inference": False,
                },
            }
        ],
    }


def test_simulated_catalog_uses_natural_names_and_runtime_pose_overrides() -> None:
    interactables = {
        "bottle_green": {
            "label": "Botella verde - objeto fragil",
            "object_class": "bottle",
            "color_name": "green",
            "x_m": 1.0,
            "y_m": 0.0,
            "risk": "fragile_or_spillable",
        }
    }

    detections = build_detection_inventory(
        interactables,
        robot_x_m=0.0,
        robot_y_m=0.0,
        robot_yaw_deg=0.0,
        entity_overrides={
            "bottle_green": {"x_m": 2.0, "y_m": 1.0, "pose_revision": "move-2"}
        },
    )

    assert len(detections) == 1
    assert detections[0].label == "Botella verde"
    assert detections[0].x_m == pytest.approx(2.0)
    assert detections[0].y_m == pytest.approx(1.0)
    assert detections[0].distance_m == pytest.approx(2.236)


def test_gateway_recomputes_simulated_relative_geometry_from_current_pose() -> None:
    right = normalize_inventory(
        _simulated_catalog_payload(x_m=2.0, y_m=0.0, yaw_deg=90.0),
        target_mode="SIMULATION",
    )["detections"][0]
    behind = normalize_inventory(
        _simulated_catalog_payload(x_m=2.0, y_m=0.0, yaw_deg=180.0),
        target_mode="SIMULATION",
    )["detections"][0]

    assert right["distance_m"] == pytest.approx(2.0)
    assert right["bearing_deg"] == pytest.approx(-90.0)
    assert right["relative_position"] == "right"
    assert behind["bearing_deg"] == pytest.approx(-180.0)
    assert behind["relative_position"] == "behind"


def test_gateway_refreshes_approach_goal_when_mobile_catalog_object_moves() -> None:
    item = normalize_inventory(
        _simulated_catalog_payload(x_m=0.0, y_m=2.0), target_mode="SIMULATION"
    )["detections"][0]

    assert item["x_m"] == pytest.approx(0.0)
    assert item["y_m"] == pytest.approx(2.0)
    assert item["distance_m"] == pytest.approx(2.0)
    assert item["bearing_deg"] == pytest.approx(90.0)
    assert item["approach_goal_source"] == "runtime_relative_pose"
    assert item["approach_goal"] == pytest.approx(
        {"x_m": 0.0, "y_m": 1.45, "yaw_deg": 90.0}
    )


def test_inventory_snapshot_drops_disappeared_object_and_accepts_reappearance() -> None:
    store = PerceptionInventoryStore(target_mode="SIMULATION")
    store.update(_simulated_catalog_payload(x_m=1.0, y_m=0.0))
    assert store.snapshot()["detection_count"] == 1

    store.update(
        {
            "scenario": "lab_discovery",
            "source": "simulated_orbital_camera_ground_truth",
            "available": True,
            "requires_real_perception_replacement": True,
            "detections": [],
        }
    )
    assert store.snapshot()["detection_count"] == 0

    store.update(_simulated_catalog_payload(x_m=-1.5, y_m=0.0))
    item = store.snapshot()["detections"][0]
    assert item["x_m"] == pytest.approx(-1.5)
    assert item["bearing_deg"] == pytest.approx(-180.0)
    assert item["stale"] is False


def test_stale_catalog_evidence_is_not_motion_ready_or_presented_as_yolo() -> None:
    inventory = normalize_inventory(
        _simulated_catalog_payload(x_m=1.0, y_m=0.0, observed=False),
        target_mode="SIMULATION",
    )
    item = inventory["detections"][0]

    assert item["stale"] is True
    assert item["motion_target_ready"] is False
    assert item["evidence"]["kind"] == "simulation_catalog"
    assert item["evidence"]["yolo_inference"] is False
    assert inventory["summary"]["simulation_catalog_count"] == 1
    assert inventory["summary"]["yolo_inference_count"] == 0


def test_real_yolo_evidence_remains_distinct_from_simulation_catalog() -> None:
    inventory = normalize_inventory(
        {
            "source": "yolo26_lidar_fusion",
            "detections": [
                {
                    "object_id": "cup_red_1",
                    "object_class": "cup",
                    "color": "red",
                    "confidence": 0.91,
                    "x_m": 1.0,
                    "y_m": 0.0,
                }
            ],
        },
        target_mode="SIMULATION",
    )

    item = inventory["detections"][0]
    assert item["evidence"]["kind"] == "yolo_inference"
    assert item["evidence"]["yolo_inference"] is True
    assert inventory["summary"]["simulation_catalog_count"] == 0
    assert inventory["summary"]["yolo_inference_count"] == 1
