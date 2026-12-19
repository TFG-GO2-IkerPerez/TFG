from __future__ import annotations

import itertools
import math
from xml.etree import ElementTree as ET

import pytest
from mock_hw.sim_catalog import (
    INTERACTABLE_OBJECTS,
    MARKER_GOALS,
    SAFE_ZONE_FALLBACKS,
    SCENARIOS,
    STATIONS,
    scenario_visual_catalog,
)
from mock_hw.simulation_interaction import (
    interaction_duration_s,
    simulation_interaction_frame,
)
import sim_world_generator as swg


PUBLIC_MARKERS = {"1", "5", "7", "23", "31", "32", "40"}
MIN_NAV_GOAL_CLEARANCE_M = 0.43


def _pose_values(element: ET.Element) -> tuple[float, ...]:
    pose = element.findtext("pose")
    assert pose is not None
    return tuple(float(value) for value in pose.split())


def _rect_clearance(left: dict[str, object], right: dict[str, object]) -> float:
    dx = max(
        abs(float(left["x_m"]) - float(right["x_m"]))
        - (float(left["sx"]) + float(right["sx"])) / 2,
        0.0,
    )
    dy = max(
        abs(float(left["y_m"]) - float(right["y_m"]))
        - (float(left["sy"]) + float(right["sy"])) / 2,
        0.0,
    )
    return math.hypot(dx, dy)


def _point_clearance(point: dict[str, object], rect: dict[str, object]) -> float:
    dx = max(
        abs(float(point["x_m"]) - float(rect["x_m"])) - float(rect["sx"]) / 2,
        0.0,
    )
    dy = max(
        abs(float(point["y_m"]) - float(rect["y_m"])) - float(rect["sy"]) / 2,
        0.0,
    )
    return math.hypot(dx, dy)


def test_public_markers_are_numbered_visual_only_floor_assets() -> None:
    root = swg.build_sdf(scenario="lab_semantic").getroot()
    declared = {
        str(station["marker_id"])
        for station in STATIONS.values()
        if station.get("marker_id") is not None
    }

    assert declared == PUBLIC_MARKERS == set(MARKER_GOALS)
    for station_name, station in STATIONS.items():
        link = root.find(f"./model/link[@name='{station_name}']")
        assert link is not None
        visual_names = {visual.attrib["name"] for visual in link.findall("visual")}
        assert {"zone_floor_decal", "zone_floor_center"} <= visual_names

        marker_id = station.get("marker_id")
        if marker_id is not None:
            marker_prefix = f"marker_{marker_id}_"
            assert f"marker_{marker_id}_plate" in visual_names
            assert f"marker_{marker_id}_border" in visual_names
            assert any(
                name.startswith(f"{marker_prefix}digit_") for name in visual_names
            )

        collisions = link.findall("collision")
        if station.get("fixture") is None:
            assert collisions == []
        else:
            assert [item.attrib["name"] for item in collisions] == ["physical_fixture"]


def test_pickup_station_materializes_a_recognizable_sample_vial() -> None:
    root = swg.build_sdf(scenario="lab_interaction").getroot()
    pickup = root.find("./model/link[@name='pickup_station']")
    assert pickup is not None
    visual_names = {visual.attrib["name"] for visual in pickup.findall("visual")}

    assert {
        "pickup_pedestal",
        "pickup_tray",
        "sample_box",
        "sample_vial",
        "sample_vial_cap",
        "sample_vial_label",
    } <= visual_names
    assert [item.attrib["name"] for item in pickup.findall("collision")] == [
        "physical_fixture"
    ]


def test_real_station_fixtures_and_office_furniture_are_collidable() -> None:
    root = swg.build_sdf(scenario="lab_office").getroot()
    _definition, stations, _interactables, obstacles = scenario_visual_catalog(
        "lab_office"
    )

    for station_name, station in stations.items():
        link = root.find(f"./model/link[@name='{station_name}']")
        assert link is not None
        collisions = link.findall("collision")
        assert len(collisions) == (1 if station.get("fixture") else 0)

    for index, obstacle in enumerate(obstacles, start=1):
        link = root.find(f"./model/link[@name='obstacle_{index:02d}']")
        assert link is not None, obstacle["short_label"]
        assert link.find("collision/geometry/box") is not None


def test_button_faces_inward_and_each_press_returns_to_released_state() -> None:
    item = INTERACTABLE_OBJECTS["button_red"]
    yaw = math.radians(float(item["yaw_deg"]))
    inward_normal = (-math.sin(yaw), math.cos(yaw))
    approach = item["approach_goal"]
    approach_vector = (
        float(approach["x_m"]) - float(item["x_m"]),
        float(approach["y_m"]) - float(item["y_m"]),
    )
    assert sum(a * b for a, b in zip(inward_normal, approach_vector)) > 0.6

    button = swg.build_interactable_sdf("button_red", dict(item)).getroot()
    panel = button.find(".//visual[@name='panel']")
    plunger_tree = swg.build_button_plunger_sdf("button_red", dict(item)).getroot()
    plunger = plunger_tree.find(".//visual[@name='push_button']")
    assert panel is not None and plunger is not None
    assert _pose_values(panel)[1] < 0.0
    assert _pose_values(plunger)[1] > _pose_values(panel)[1]
    assert plunger.findtext("geometry/cylinder/radius") == "0.07"

    duration = interaction_duration_s("press_button")
    for _repeat in range(2):
        released_before = simulation_interaction_frame("press_button", 0.0)
        pressed = simulation_interaction_frame("press_button", duration * 0.46)
        released_after = simulation_interaction_frame("press_button", duration)
        assert released_before.button_depression_m == 0.0
        assert pressed.button_depression_m > 0.0
        assert released_after.button_depression_m == 0.0


def test_lab_obstacles_has_spacious_corridors_and_clear_public_goals() -> None:
    _definition, stations, interactables, obstacles = scenario_visual_catalog(
        "lab_obstacles"
    )
    assert {str(item["maze_role"]) for item in obstacles} == {
        "entry_north_baffle",
        "central_south_baffle",
        "exit_north_baffle",
        "west_entry_gate",
        "east_exit_gate",
    }
    assert all(min(float(item["sx"]), float(item["sy"])) == 0.14 for item in obstacles)

    for left, right in itertools.combinations(obstacles, 2):
        # Las paredes forman un slalom reconocible, pero nunca se tocan ni
        # cierran un paso del ancho de la base con margen.
        assert _rect_clearance(left, right) >= 0.55

    goals: list[tuple[str, dict[str, object]]] = []
    for station_name, station in stations.items():
        goals.append((f"station:{station_name}", station))
        marker_id = station.get("marker_id")
        if marker_id is not None:
            goals.append((f"marker:{marker_id}", MARKER_GOALS[str(marker_id)]))
    for object_name, item in interactables.items():
        goals.append((f"object:{object_name}", item["approach_goal"]))

    for goal_name, goal in goals:
        clearance = min(_point_clearance(goal, wall) for wall in obstacles)
        required = (
            MIN_NAV_GOAL_CLEARANCE_M
            if goal_name in {"station:checkpoint_32", "marker:32"}
            else 0.6
        )
        assert clearance >= required, goal_name


def test_recovery_points_clear_physical_geometry_in_every_scenario() -> None:
    for scenario in SCENARIOS:
        _definition, stations, interactables, obstacles = scenario_visual_catalog(
            scenario
        )
        occupied = [dict(item) for item in obstacles]
        for object_name, item in interactables.items():
            collision_x, collision_y, _collision_z = item["collision"]
            occupied.append(
                {
                    "x_m": item["x_m"],
                    "y_m": item["y_m"],
                    "sx": collision_x,
                    "sy": collision_y,
                    "name": object_name,
                }
            )
        for station_name, station in stations.items():
            if station_name == "safe_zone":
                continue
            for rect in swg.StationFactory(
                station_name, station
            ).occupancy_rectangles():
                occupied.append(
                    {
                        "x_m": rect.x_m,
                        "y_m": rect.y_m,
                        "sx": rect.sx_m,
                        "sy": rect.sy_m,
                        "name": station_name,
                    }
                )

        for goal in SAFE_ZONE_FALLBACKS:
            assert min(_point_clearance(goal, item) for item in occupied) >= 0.6, (
                scenario,
                goal,
            )


@pytest.mark.parametrize(
    "scenario", ["lab_semantic", "lab_interaction", "lab_office", "lab_obstacles"]
)
def test_ground_object_approach_poses_clear_static_geometry(scenario: str) -> None:
    _definition, stations, interactables, obstacles = scenario_visual_catalog(scenario)
    static_rectangles = [dict(item) for item in obstacles]
    for station_name, station in stations.items():
        for rect in swg.StationFactory(station_name, station).occupancy_rectangles():
            static_rectangles.append(
                {
                    "x_m": rect.x_m,
                    "y_m": rect.y_m,
                    "sx": rect.sx_m,
                    "sy": rect.sy_m,
                }
            )

    for object_name, item in interactables.items():
        approach = item.get("approach_goal")
        if not isinstance(approach, dict):
            continue
        own_clearance = math.hypot(
            float(approach["x_m"]) - float(item["x_m"]),
            float(approach["y_m"]) - float(item["y_m"]),
        )
        assert own_clearance >= 0.7, object_name
        for rect in static_rectangles:
            assert _point_clearance(approach, rect) >= 0.43, (
                scenario,
                object_name,
                rect,
            )
