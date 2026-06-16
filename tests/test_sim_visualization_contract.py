from __future__ import annotations

import json
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from mock_hw.sim_catalog import (
    INTERACTABLE_OBJECTS,
    SCENARIOS,
    SEMANTIC_OBSTACLES,
    STATIONS,
    scenario_visual_catalog,
)
from mock_hw.turtlebot_sim_adapter import RVIZ_LABEL_STYLES, _compact_label
from mock_hw.turtlebot_sim_adapter import _goal_float

REPO_ROOT = Path(__file__).resolve().parents[1]
RVIZ_PROFILES = (
    REPO_ROOT / "config/rviz/voice_nav2_sim_demo.rviz",
    REPO_ROOT / "config/rviz/voice_nav2_sim_demo_software.rviz",
)
HRI_LAUNCH = (
    REPO_ROOT / "ros2_ws/src/bringup/robot_bringup/launch/voice_nav2_sim_demo.launch.py"
)
SEMANTIC_SDF = REPO_ROOT / "config/gazebo/tfg_demo_stations.sdf"
SEMANTIC_METADATA = REPO_ROOT / "config/maps/tfg_semantic_demo_metadata.json"


def test_sim_rviz_camera_displays_use_humble_topic_property() -> None:
    expected_topics = (
        "/tfg/sim_demo/front_camera/image_raw",
        "/tfg/sim_demo/external_camera/image_raw",
    )
    for profile in RVIZ_PROFILES:
        content = profile.read_text(encoding="utf-8")
        assert "Image Topic:" not in content, profile
        assert content.count("Class: rviz_default_plugins/Image") == 2, profile
        for topic in expected_topics:
            assert f"Value: {topic}" in content, (profile, topic)


def test_hri_launch_propagates_simulation_clock_to_both_nodes() -> None:
    content = HRI_LAUNCH.read_text(encoding="utf-8")
    assert 'DeclareLaunchArgument(\n                "use_sim_time"' in content
    assert content.count('"use_sim_time": use_sim_time') == 2


def test_hri_launch_propagates_selected_visual_scenario() -> None:
    content = HRI_LAUNCH.read_text(encoding="utf-8")
    assert 'DeclareLaunchArgument(\n                "scenario"' in content
    assert '"scenario": scenario' in content


def test_scenario_visual_catalog_filters_visible_entities() -> None:
    assert set(SCENARIOS) == {
        "lab_basic",
        "lab_semantic",
        "lab_obstacles",
        "lab_interaction",
        "lab_stress",
    }

    _, basic_stations, basic_interactables, basic_obstacles = scenario_visual_catalog(
        "lab_basic"
    )
    _, interaction_stations, interaction_interactables, _ = scenario_visual_catalog(
        "lab_interaction"
    )
    _, _, _, obstacle_course = scenario_visual_catalog("lab_obstacles")

    assert set(basic_stations) == {"safe_zone", "inspection_station", "checkpoint_32"}
    assert set(basic_interactables) == {"ball_orange", "bottle_green"}
    assert len(basic_obstacles) == 1
    assert set(interaction_stations) == {
        "safe_zone",
        "inspection_station",
        "pickup_station",
        "yellow_target",
    }
    assert set(interaction_interactables) == {
        "bottle_green",
        "ball_orange",
        "box_blue",
        "button_red",
    }
    assert len(obstacle_course) == 5

    with pytest.raises(ValueError, match="Escenario no soportado"):
        scenario_visual_catalog("unknown")


def test_rviz_semantic_labels_are_compact_and_layered() -> None:
    assert float(RVIZ_LABEL_STYLES["station"]["z"]) > float(
        RVIZ_LABEL_STYLES["object"]["z"]
    )
    assert float(RVIZ_LABEL_STYLES["object"]["z"]) > float(
        RVIZ_LABEL_STYLES["obstacle"]["z"]
    )
    assert float(RVIZ_LABEL_STYLES["station"]["scale"]) > float(
        RVIZ_LABEL_STYLES["object"]["scale"]
    )
    assert float(RVIZ_LABEL_STYLES["object"]["scale"]) > float(
        RVIZ_LABEL_STYLES["obstacle"]["scale"]
    )

    entities = (
        [("station", item) for item in STATIONS.values()]
        + [("object", item) for item in INTERACTABLE_OBJECTS.values()]
        + [("obstacle", item) for item in SEMANTIC_OBSTACLES]
    )
    for category, entity in entities:
        max_chars = int(RVIZ_LABEL_STYLES[category]["max_chars"])
        label = _compact_label(entity["short_label"], max_chars=max_chars)
        lines = label.splitlines()
        assert 1 <= len(lines) <= 2, (category, label)
        assert all(1 <= len(line) <= max_chars for line in lines), (
            category,
            label,
            max_chars,
        )
        assert label == entity["short_label"], (
            "catalog label should already be presentation-safe",
            category,
            entity["short_label"],
            label,
        )


def test_semantic_world_contains_portable_conversational_objects() -> None:
    expected = {"bottle_green", "ball_orange", "box_blue", "button_red"}
    metadata = json.loads(SEMANTIC_METADATA.read_text(encoding="utf-8"))
    root = ET.parse(SEMANTIC_SDF)
    links = {link.attrib["name"] for link in root.findall("./model/link")}

    assert expected == set(metadata["interactable_objects"])
    assert {f"interactable_{name}" for name in expected}.issubset(links)
    assert not root.findall(".//mesh")


ADAPTER_SOURCE = (
    REPO_ROOT / "ros2_ws/src/mocks/mock_hw/mock_hw/turtlebot_sim_adapter.py"
).read_text(encoding="utf-8")


def _find_visual_target_block() -> str:
    start = ADAPTER_SOURCE.index('action == "find_visual_target"')
    end = ADAPTER_SOURCE.index('action == "pick_marker_object"', start)
    return ADAPTER_SOURCE[start:end]


def test_visual_target_goal_uses_parser_coords_not_station_fallback() -> None:
    # REGRESION: el objeto NO debe resolverse por nombre contra self.stations (zonas)
    # -> caia siempre al fallback yellow_target y TODOS los objetos iban al mismo
    # sitio equivocado. Debe usar las coords (x_m/y_m) que da el parser.
    block = _find_visual_target_block()
    assert "self.stations.get(target_name" not in block
    assert '_goal_float(parameters.get("x_m")' in block
    assert '_goal_float(parameters.get("y_m")' in block


def test_visual_target_goal_float_falls_back_on_partial_payload() -> None:
    assert _goal_float("1.25", 9.0) == 1.25
    assert _goal_float(None, 9.0) == 9.0
    assert _goal_float("bad", 9.0) == 9.0


def test_parser_object_commands_resolve_to_real_catalog_approach_goal() -> None:
    # Coherencia parser <-> sim_catalog: cada comando de objeto del grafo lleva al
    # approach_goal real del objeto en el catalogo de simulacion.
    from control_center.action_catalog import OBJECT_COMMANDS
    from intent_parser import RuleIntentParser

    parser = RuleIntentParser()
    for key, command in OBJECT_COMMANDS.items():
        goal = INTERACTABLE_OBJECTS[key]["approach_goal"]
        params = parser.parse(command).parameters
        assert round(float(params["x_m"]), 2) == round(float(goal["x_m"]), 2), key
        assert round(float(params["y_m"]), 2) == round(float(goal["y_m"]), 2), key
