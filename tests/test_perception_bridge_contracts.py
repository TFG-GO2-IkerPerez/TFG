"""Contrato de percepcion sim-to-real: tipos, inventario y regla 2D-sin-coords.

Offline: no ROS, no Ultralytics, no red.
"""

from __future__ import annotations

import json
import math

import pytest
from perception_bridge.contracts import (
    PERCEPTION_INVENTORY_SCHEMA,
    BoundingBox2D,
    Detection2D,
    LocalizedObservation,
    PerceivedObject,
    affordances_for_class,
    clamp_confidence,
    is_spatially_validated_source,
    spatial_validation_modality,
)
from perception_bridge.inventory import (
    build_2d_inventory,
    build_localized_inventory,
    build_mixed_inventory,
)


def test_bounding_box_geometry_and_validation() -> None:
    box = BoundingBox2D(10, 20, 110, 220)
    assert box.width == 100 and box.height == 200
    assert box.area == 20000
    assert box.center == (60, 120)
    with pytest.raises(ValueError):
        BoundingBox2D(100, 0, 10, 50)
    with pytest.raises(ValueError):
        BoundingBox2D(math.nan, 0, 10, 50)


def test_detection_clamps_confidence_and_requires_class() -> None:
    assert clamp_confidence(2.0) == 1.0 and clamp_confidence(-1.0) == 0.0
    assert clamp_confidence(math.nan) == 0.0
    assert clamp_confidence(math.inf) == 0.0
    det = Detection2D("ball", 1.5, BoundingBox2D(0, 0, 10, 10))
    assert det.confidence == 1.0
    with pytest.raises(ValueError):
        Detection2D("", 0.5, BoundingBox2D(0, 0, 1, 1))


def test_localized_observation_rejects_non_finite_spatial_evidence() -> None:
    detection = Detection2D("ball", 0.9, BoundingBox2D(0, 0, 10, 10))
    with pytest.raises(ValueError, match="finitas"):
        LocalizedObservation(detection, math.nan, 0.0, 1.0, 0.0, "map", "lidar_fusion")
    with pytest.raises(ValueError, match="approach_goal"):
        LocalizedObservation(
            detection,
            1.0,
            0.0,
            1.0,
            0.0,
            "map",
            "lidar_fusion",
            approach_goal={"x_m": 0.5, "y_m": 0.0},
        )


def test_perceived_object_2d_never_exposes_coordinates() -> None:
    det = Detection2D("bottle", 0.9, BoundingBox2D(0, 0, 10, 30), color="green")
    obj = PerceivedObject.from_detection(det, object_id="bottle_green_1")
    data = obj.to_dict()
    assert data["localized"] is False
    assert data["validated"] is False
    assert data["motion_target_ready"] is False
    assert data["spatial_validation"]["status"] == "not_localized"
    for forbidden in ("x_m", "y_m", "approach_goal", "distance_m", "bearing_deg"):
        assert forbidden not in data, forbidden
    assert data["object_id"] == data["name"] == "bottle_green_1"


def test_perceived_object_localized_exposes_validated_coordinates() -> None:
    det = Detection2D("ball", 0.92, BoundingBox2D(0, 0, 10, 10), color="orange")
    obs = LocalizedObservation(
        detection=det,
        x_m=1.5,
        y_m=0.2,
        distance_m=1.52,
        bearing_deg=7.5,
        frame_id="map",
        source="depth_camera_info_tf",
        approach_goal={"x_m": 1.0, "y_m": 0.2, "yaw_deg": 0.0},
    )
    data = PerceivedObject.from_observation(obs, object_id="ball_orange_1").to_dict()
    assert data["localized"] is True
    assert data["validated"] is True
    assert data["motion_target_ready"] is True
    assert data["spatial_validation"]["modality"] == "depth_tf"
    assert data["spatial_validation"]["status"] == "validated"
    assert data["x_m"] == 1.5 and data["y_m"] == 0.2
    assert data["frame_id"] == "map"
    assert data["approach_goal"] == {"x_m": 1.0, "y_m": 0.2, "yaw_deg": 0.0}


def test_map_localized_object_without_robot_pose_stays_observation_only() -> None:
    det = Detection2D("bottle", 0.94, BoundingBox2D(0, 0, 10, 20), color="green")
    obs = LocalizedObservation(
        detection=det,
        x_m=1.25,
        y_m=-0.35,
        distance_m=None,
        bearing_deg=None,
        frame_id="map",
        source="yolo26_external_rgbd_map",
        robot_pose_ready=False,
    )

    data = PerceivedObject.from_observation(obs, object_id="bottle_green_1").to_dict()

    assert data["localized"] is True
    assert data["validated"] is True
    assert data["robot_pose_ready"] is False
    assert data["approach_goal_ready"] is False
    assert data["motion_target_ready"] is False
    assert data["spatial_validation"]["status"] == "robot_pose_unavailable"
    assert data["x_m"] == 1.25 and data["y_m"] == -0.35
    assert "distance_m" not in data and "bearing_deg" not in data
    assert "approach_goal" not in data


def test_localized_low_confidence_is_not_validated() -> None:
    det = Detection2D("box", 0.3, BoundingBox2D(0, 0, 10, 10), color="blue")
    obs = LocalizedObservation(det, 1.0, 0.0, 1.0, 0.0, "map", "lidar_fusion")
    obj = PerceivedObject.from_observation(
        obs, object_id="box_blue_1", min_confidence=0.5
    )
    assert obj.localized is True and obj.validated is False
    assert obj.motion_target_ready is False


def test_temporally_unstable_localization_never_authorizes_motion() -> None:
    det = Detection2D("ball", 0.92, BoundingBox2D(0, 0, 10, 10), color="orange")
    obs = LocalizedObservation(
        det,
        1.0,
        0.0,
        1.0,
        0.0,
        "map",
        "depth_camera_info_tf",
    )
    data = PerceivedObject.from_observation(
        obs,
        object_id="ball_orange_1",
        temporal_stability_required=True,
        temporal_stable=False,
        consecutive_valid_observations=2,
        observation_span_s=0.15,
        position_spread_m=0.02,
    ).to_dict()

    assert data["validated"] is True
    assert data["motion_target_ready"] is False
    assert data["spatial_validation"]["status"] == "temporally_unstable"
    assert data["temporal_stability"]["consecutive_valid_observations"] == 2


def test_localized_untrusted_spatial_source_is_not_motion_ready() -> None:
    det = Detection2D("bottle", 0.95, BoundingBox2D(0, 0, 10, 20), color="green")
    obs = LocalizedObservation(det, 1.2, -0.1, 1.2, -4.0, "map", "visual_pose_guess")
    obj = PerceivedObject.from_observation(obs, object_id="bottle_green_1")
    data = obj.to_dict()
    assert obj.localized is True
    assert obj.validated is False
    assert data["motion_target_ready"] is False
    assert data["spatial_validation"]["status"] == "untrusted_spatial_source"
    assert data["x_m"] == 1.2


def test_spatial_validation_sources_are_explicit() -> None:
    assert spatial_validation_modality("yolo26_depth_camera_info_tf") == "depth_tf"
    assert spatial_validation_modality("lidar_fusion") == "lidar"
    assert is_spatially_validated_source("visual_pose_guess") is False


def test_affordances_conservative_and_backpack_is_d1_gated() -> None:
    # Debe coincidir con mock_hw.environment_discovery (anti-drift).
    assert "push_object" in affordances_for_class("ball")
    assert "press_button" in affordances_for_class("button")
    assert affordances_for_class("backpack") == (
        "approach",
        "take_snapshot",
        "inspect_object",
        "hold_if_d1_validated",
    )
    assert affordances_for_class("cup") == (
        "approach",
        "take_snapshot",
        "inspect_object",
        "hold_if_d1_validated",
    )
    assert affordances_for_class("person") == (
        "approach",
        "conversation",
        "report_status",
        "ask_for_permission",
        "take_snapshot_with_permission",
    )
    assert "grasp_object" not in affordances_for_class("backpack")
    assert "push_object" not in affordances_for_class("chair")
    # La persona puede aproximarse, pero nunca empujar/agarrar/pulsar (contacto).
    assert "approach" in affordances_for_class("person")
    assert "push_object" not in affordances_for_class("person")
    assert "grasp_object" not in affordances_for_class("person")
    assert "press_button" not in affordances_for_class("person")
    # Clase desconocida -> solo lectura.
    assert affordances_for_class("dragon") == (
        "approach",
        "take_snapshot",
        "inspect_object",
    )


def test_2d_inventory_marks_duplicates_ambiguous_and_is_json_stable() -> None:
    detections = [
        Detection2D("ball", 0.9, BoundingBox2D(0, 0, 10, 10), color="orange"),
        Detection2D("ball", 0.8, BoundingBox2D(20, 0, 30, 10), color="orange"),
        Detection2D("bottle", 0.85, BoundingBox2D(40, 0, 50, 30), color="green"),
    ]
    inv = build_2d_inventory(detections, updated_at="2026-06-19T00:00:00+00:00")
    data = inv.to_dict()
    assert data["schema"] == PERCEPTION_INVENTORY_SCHEMA
    assert data["detection_count"] == 3
    by_id = {item["object_id"]: item for item in data["detections"]}
    assert by_id["ball_orange_1"]["ambiguous"] is True
    assert by_id["ball_orange_2"]["ambiguous"] is True
    assert by_id["bottle_green_1"]["ambiguous"] is False
    # Ningun objeto 2D expone coordenadas.
    assert all("x_m" not in item for item in data["detections"])
    # JSON determinista (sort_keys).
    assert inv.to_json() == json.dumps(data, ensure_ascii=False, sort_keys=True)


def test_2d_native_track_id_does_not_claim_a_persistent_inventory_identity() -> None:
    inventory = build_2d_inventory(
        [
            Detection2D(
                "ball",
                0.9,
                BoundingBox2D(0, 0, 10, 10),
                color="orange",
                track_id=42,
            )
        ],
        updated_at="t",
    ).to_dict()

    item = inventory["detections"][0]
    assert item["object_id"] == "ball_orange_1"
    assert "track_id" not in item


def test_localized_inventory_includes_coordinates() -> None:
    det = Detection2D("button", 0.9, BoundingBox2D(0, 0, 10, 10), color="red")
    obs = LocalizedObservation(
        det, 2.0, -0.4, 2.04, -11.3, "map", "depth_camera_info_tf"
    )
    inv = build_localized_inventory([obs], updated_at="t")
    item = inv.to_dict()["detections"][0]
    assert item["localized"] is True and item["x_m"] == 2.0
    assert inv.to_dict()["summary"]["localized_count"] == 1
    assert inv.to_dict()["summary"]["motion_ready_count"] == 1


def test_duplicate_localized_objects_are_valid_but_semantically_ambiguous() -> None:
    observations = [
        LocalizedObservation(
            Detection2D("ball", 0.9, BoundingBox2D(0, 0, 10, 10), color="blue"),
            x,
            0.0,
            abs(x),
            0.0,
            "map",
            "depth_tf",
        )
        for x in (1.0, 2.0)
    ]
    items = build_localized_inventory(observations, updated_at="t").to_dict()[
        "detections"
    ]
    assert all(item["ambiguous"] for item in items)
    assert all(item["validated"] for item in items)
    assert all(item["motion_target_ready"] for item in items)


def test_mixed_inventory_preserves_localized_and_2d_only_objects() -> None:
    localized_detection = Detection2D(
        "ball", 0.94, BoundingBox2D(0, 0, 10, 10), color="orange"
    )
    localized = build_localized_inventory(
        [
            LocalizedObservation(
                localized_detection,
                1.0,
                0.2,
                1.02,
                11.3,
                "map",
                "yolo26_lidar_fusion",
            )
        ],
        updated_at="earlier",
    ).detections
    unlocalized = Detection2D(
        "bottle", 0.91, BoundingBox2D(20, 0, 30, 20), color="green"
    )

    data = build_mixed_inventory(
        localized,
        [unlocalized],
        updated_at="now",
    ).to_dict()

    assert data["mode"] == "mixed_spatial_2d"
    assert data["detection_count"] == 2
    assert data["summary"]["localized_count"] == 1
    assert data["summary"]["motion_ready_count"] == 1
    by_class = {item["object_class"]: item for item in data["detections"]}
    assert by_class["ball"]["motion_target_ready"] is True
    assert by_class["bottle"]["motion_target_ready"] is False
    assert by_class["bottle"]["object_id"] == "bottle_green_2d_1"
    for forbidden in ("x_m", "y_m", "distance_m", "approach_goal"):
        assert forbidden not in by_class["bottle"]


def test_mixed_inventory_marks_same_class_and_color_ambiguous() -> None:
    detection = Detection2D("ball", 0.93, BoundingBox2D(0, 0, 10, 10), color="blue")
    localized = build_localized_inventory(
        [LocalizedObservation(detection, 1.0, 0.0, 1.0, 0.0, "map", "scan_fusion")],
        updated_at="earlier",
    ).detections

    items = build_mixed_inventory(
        localized,
        [Detection2D("ball", 0.8, BoundingBox2D(20, 0, 30, 10), color="blue")],
        updated_at="now",
    ).to_dict()["detections"]

    assert len({item["object_id"] for item in items}) == 2
    assert all(item["ambiguous"] for item in items)
    assert sum(bool(item["motion_target_ready"]) for item in items) == 1
