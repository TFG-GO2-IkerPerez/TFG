from __future__ import annotations

import math

from mock_hw.environment_discovery import (
    affordances_for_object,
    build_detection_inventory,
    catalog_allows_interaction,
    discovery_inventory_for_scenario,
    invalidated_discovery_inventory_for_scenario,
)
from mock_hw.sim_catalog import (
    DISCOVERY_BASES,
    DISCOVERY_DEFAULT_MAX_OBJECTS,
    DISCOVERY_SUPPORTED_CLASSES,
    scenario_visual_catalog,
)


def test_lab_discovery_inventory_exposes_perception_contract(monkeypatch) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")

    inventory = discovery_inventory_for_scenario("lab_discovery")
    detections = inventory["detections"]

    assert inventory["mode"] == "semantic_discovery_ground_truth"
    assert inventory["requires_real_perception_replacement"] is True
    assert len(detections) == DISCOVERY_DEFAULT_MAX_OBJECTS
    assert {item["object_class"] for item in detections} == set(
        DISCOVERY_SUPPORTED_CLASSES
    )


def test_lab_semantic_inventory_preserves_object_color_selectors() -> None:
    inventory = discovery_inventory_for_scenario("lab_semantic", max_range_m=10.0)
    observed = {
        item["object_id"]: (item["object_class"], item["color"])
        for item in inventory["detections"]
    }

    assert observed == {
        "ball_orange": ("ball", "orange"),
        "bottle_green": ("bottle", "green"),
        "box_blue": ("box", "blue"),
        "button_red": ("button", "red"),
    }


def test_discovery_invalidation_publishes_empty_unusable_revision() -> None:
    inventory = invalidated_discovery_inventory_for_scenario(
        "lab_discovery",
        updated_at="2026-07-15T10:00:00.000001+00:00",
        scan_state="scanning",
        reason="Nuevo reconocimiento en curso.",
    )

    assert inventory["available"] is False
    assert inventory["detections"] == []
    assert inventory["scan_state"] == "scanning"
    assert inventory["updated_at"] == "2026-07-15T10:00:00.000001+00:00"
    assert inventory["invalid_reason"] == "Nuevo reconocimiento en curso."


def test_discovery_failure_states_stay_unusable() -> None:
    for scan_state in ("failed", "canceled", "camera_unavailable"):
        inventory = invalidated_discovery_inventory_for_scenario(
            "lab_discovery",
            updated_at=f"2026-07-15T10:00:0{len(scan_state)}.000001+00:00",
            scan_state=scan_state,
            reason=f"Reconocimiento {scan_state}.",
        )

        assert inventory["available"] is False
        assert inventory["detections"] == []
        assert inventory["scan_state"] == scan_state


def test_discovery_affordances_follow_object_class(monkeypatch) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")
    _definition, _stations, interactables, _obstacles = scenario_visual_catalog(
        "lab_discovery"
    )

    detections = {
        item.object_id: item for item in build_detection_inventory(interactables)
    }
    by_class = {}
    for detection in detections.values():
        by_class.setdefault(detection.object_class, []).append(detection)

    assert all("push_object" in item.affordances for item in by_class["ball"])
    assert all("grasp_object" in item.affordances for item in by_class["bottle"])
    assert all("press_button" in item.affordances for item in by_class["button"])
    assert all("grasp_object" not in item.affordances for item in by_class["box"])
    assert all("push_object" not in item.affordances for item in by_class["cup"])
    # Persona: aproximable a distancia social (tiene approach_goal y affordance
    # "approach"), pero NUNCA contacto (push/grasp/press).
    assert all(item.approach_goal is not None for item in by_class["person"])
    assert all("approach" in item.affordances for item in by_class["person"])
    assert all("push_object" not in item.affordances for item in by_class["person"])
    assert all("grasp_object" not in item.affordances for item in by_class["person"])


def test_mock_interactions_use_catalog_semantics_not_claimed_parameters() -> None:
    assert catalog_allows_interaction("push_object", {"object_class": "ball"})
    assert catalog_allows_interaction("grasp_object", {"object_class": "bottle"})
    assert catalog_allows_interaction("press_button", {"object_class": "button"})
    assert not catalog_allows_interaction("push_object", {"object_class": "bottle"})
    assert not catalog_allows_interaction("grasp_object", {"object_class": "person"})
    assert not catalog_allows_interaction("press_button", None)


def test_extended_discovery_classes_have_conservative_affordances() -> None:
    # Clases nuevas de descubrimiento. Conservadoras: taza es fragil y persona se
    # aproxima a distancia social pero nunca expone contacto fisico.
    extended = {base["object_class"] for base in DISCOVERY_BASES.values()}
    assert extended == {"cone", "backpack", "chair", "cup", "person"}
    for object_class in extended - {"person"}:
        affordances = affordances_for_object(object_class)
        assert {"approach", "take_snapshot", "inspect_object"} <= set(affordances)
        assert "push_object" not in affordances
        assert "press_button" not in affordances
    assert "hold_if_d1_validated" in affordances_for_object("backpack")
    assert "hold_if_d1_validated" in affordances_for_object("cup")
    assert "grasp_object" not in affordances_for_object("backpack")
    assert "grasp_object" not in affordances_for_object("cone")
    assert "grasp_object" not in affordances_for_object("chair")
    person_affordances = affordances_for_object("person")
    assert person_affordances == (
        "approach",
        "conversation",
        "report_status",
        "ask_for_permission",
        "take_snapshot_with_permission",
    )
    # Aproximacion si, contacto no.
    assert "push_object" not in person_affordances
    assert "grasp_object" not in person_affordances
    assert "press_button" not in person_affordances


def test_discovery_marks_only_same_class_color_duplicates_ambiguous() -> None:
    interactables = {
        "ball_a": {
            "label": "Pelota naranja A",
            "object_class": "ball",
            "color_name": "orange",
            "x_m": 1.0,
            "y_m": 0.0,
            "approach_goal": {"x_m": 0.4, "y_m": 0.0, "yaw_deg": 0.0},
            "risk": "low",
        },
        "ball_b": {
            "label": "Pelota naranja B",
            "object_class": "ball",
            "color_name": "orange",
            "x_m": 0.0,
            "y_m": 1.0,
            "approach_goal": {"x_m": 0.0, "y_m": 0.4, "yaw_deg": 90.0},
            "risk": "low",
        },
        "bottle": {
            "label": "Botella verde",
            "object_class": "bottle",
            "color_name": "green",
            "x_m": -1.0,
            "y_m": 0.0,
            "approach_goal": {"x_m": -0.4, "y_m": 0.0, "yaw_deg": 180.0},
            "risk": "fragile",
        },
    }

    detections = {
        item.object_id: item for item in build_detection_inventory(interactables)
    }

    assert detections["ball_a"].ambiguous is True
    assert detections["ball_b"].ambiguous is True
    assert detections["bottle"].ambiguous is False


def test_discovery_objects_start_outside_initial_collision_radius(monkeypatch) -> None:
    import math

    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")
    monkeypatch.setenv("TFG_DISCOVERY_MIN_OBJECTS", "8")
    monkeypatch.setenv("TFG_DISCOVERY_MAX_OBJECTS", "8")
    _definition, _stations, interactables, _obstacles = scenario_visual_catalog(
        "lab_discovery"
    )

    initial_pose = (0.0, 0.0)
    for key, item in interactables.items():
        distance = math.hypot(
            item["x_m"] - initial_pose[0], item["y_m"] - initial_pose[1]
        )
        assert distance >= 0.95, key
        approach = item.get("approach_goal")
        if isinstance(approach, dict):
            standoff = math.hypot(
                item["x_m"] - approach["x_m"], item["y_m"] - approach["y_m"]
            )
            minimum = 0.95 if item.get("object_class") == "person" else 1.15
            assert standoff >= minimum, key


def test_discovery_count_is_seeded_and_configurable(monkeypatch) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_MIN_OBJECTS", "6")
    monkeypatch.setenv("TFG_DISCOVERY_MAX_OBJECTS", "6")
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "11")
    first = discovery_inventory_for_scenario("lab_discovery")
    second = discovery_inventory_for_scenario("lab_discovery")

    assert len(first["detections"]) == 8
    assert first == second

    monkeypatch.setenv("TFG_DISCOVERY_SEED", "12")
    third = discovery_inventory_for_scenario("lab_discovery")

    assert len(third["detections"]) == 8
    assert [item["object_id"] for item in first["detections"]] != [
        item["object_id"] for item in third["detections"]
    ] or [item["x_m"] for item in first["detections"]] != [
        item["x_m"] for item in third["detections"]
    ]


def test_discovery_inventory_uses_lab_discovery_center_pose(monkeypatch) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")
    monkeypatch.setenv("TFG_DISCOVERY_MIN_OBJECTS", "8")
    monkeypatch.setenv("TFG_DISCOVERY_MAX_OBJECTS", "8")

    inventory = discovery_inventory_for_scenario("lab_discovery")

    assert inventory["scan_origin"] == {"x_m": 0.0, "y_m": 0.0, "yaw_deg": 0.0}
    detections = {item["object_id"]: item for item in inventory["detections"]}
    sample = detections["discovery_box_blue_1"]
    expected_center_distance = round(math.hypot(sample["x_m"], sample["y_m"]), 3)
    assert sample["distance_m"] == expected_center_distance
    assert len(detections) == 8

    legacy_offset_inventory = discovery_inventory_for_scenario(
        "lab_discovery", robot_x_m=-2.0, robot_y_m=-0.5
    )
    legacy_detections = {
        item["object_id"]: item for item in legacy_offset_inventory["detections"]
    }
    assert len(legacy_detections) < len(detections)
    if "discovery_box_blue_1" in legacy_detections:
        assert (
            legacy_detections["discovery_box_blue_1"]["distance_m"]
            != sample["distance_m"]
        )


def test_smoke_layout_covers_all_scan_octants(monkeypatch) -> None:
    """The fixed eight-object smoke layout exercises the entire 360-degree scan."""

    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")
    monkeypatch.setenv("TFG_DISCOVERY_MIN_OBJECTS", "8")
    monkeypatch.setenv("TFG_DISCOVERY_MAX_OBJECTS", "8")

    inventory = discovery_inventory_for_scenario("lab_discovery")
    detections = inventory["detections"]

    assert len(detections) == 8
    octants = {
        int(((float(item["bearing_deg"]) + 22.5) % 360.0) // 45.0)
        for item in detections
    }
    assert octants == set(range(8))
