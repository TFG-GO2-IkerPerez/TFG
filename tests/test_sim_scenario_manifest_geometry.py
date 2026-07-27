"""Cross-contract checks for generated scenario assets and navigable geometry."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from mock_hw.sim_catalog import (
    GEOFENCE_BOUNDS,
    INTERACTABLE_OBJECTS,
    MARKER_GOALS,
    SCENARIOS,
    STATIONS,
    scenario_visual_catalog,
)
import sim_world_generator as swg


MIN_FIXTURE_CLEARANCE_M = 0.43


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_generated_manifests_match_visible_scenario_inventory(
    scenario: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")
    monkeypatch.setenv("TFG_DISCOVERY_MIN_OBJECTS", "12")
    monkeypatch.setenv("TFG_DISCOVERY_MAX_OBJECTS", "12")
    scenario_dir = tmp_path / scenario
    objects_dir = scenario_dir / "objects"
    swg.write_map(scenario_dir, scenario=scenario)
    swg.write_interactable_sdfs(objects_dir, scenario=scenario)

    metadata = json.loads(
        (scenario_dir / "tfg_semantic_demo_metadata.json").read_text(encoding="utf-8")
    )
    object_manifest = json.loads(
        (objects_dir / "manifest.json").read_text(encoding="utf-8")
    )
    _definition, stations, interactables, obstacles = scenario_visual_catalog(scenario)
    expected = {
        "schema": "tfg.simulation.scenario-manifest.v1",
        "destination_keys": list(stations),
        "marker_ids": [
            str(station["marker_id"])
            for station in stations.values()
            if station.get("marker_id") is not None
        ],
        "inventory_keys": list(interactables),
        "obstacle_keys": [str(item["short_label"]) for item in obstacles],
    }

    assert metadata["scenario_manifest"] == expected
    assert object_manifest["scenario_manifest"] == expected
    assert [asset["key"] for asset in object_manifest["assets"]] == sorted(
        expected["inventory_keys"]
    )
    assert set(expected["marker_ids"]) <= set(MARKER_GOALS)


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_station_world_contains_only_scenario_destinations(scenario: str) -> None:
    _definition, stations, _interactables, _obstacles = scenario_visual_catalog(
        scenario
    )
    model = swg.build_sdf(scenario=scenario).getroot().find("model")
    assert model is not None
    links = {link.attrib["name"]: link for link in model.findall("link")}

    assert set(stations) <= set(links)
    assert (set(STATIONS) - set(stations)).isdisjoint(links)
    for station_key, station in stations.items():
        marker_id = station.get("marker_id")
        marker_visuals = links[station_key].findall("visual")
        marker_names = {
            visual.attrib["name"]
            for visual in marker_visuals
            if visual.attrib["name"].startswith("marker_")
        }
        if marker_id is None:
            assert marker_names == set()
            continue
        assert f"marker_{marker_id}_plate" in marker_names
        assert f"marker_{marker_id}_border" in marker_names
        assert all(
            float((visual.findtext("pose") or "0 0 0").split()[2]) <= 0.04
            for visual in marker_visuals
            if visual.attrib["name"] in marker_names
        )
        assert all(
            not collision.attrib["name"].startswith("marker_")
            for collision in links[station_key].findall("collision")
        )


def test_station_fixtures_are_offset_from_their_navigation_pads() -> None:
    for station_key, station in STATIONS.items():
        fixture = station.get("fixture")
        if not isinstance(fixture, dict):
            continue
        dx = max(
            abs(float(fixture["offset_x_m"])) - float(fixture["sx"]) / 2,
            0.0,
        )
        dy = max(
            abs(float(fixture["offset_y_m"])) - float(fixture["sy"]) / 2,
            0.0,
        )
        assert math.hypot(dx, dy) >= MIN_FIXTURE_CLEARANCE_M, station_key


def test_station_fixtures_leave_the_safe_zone_egress_side_open() -> None:
    safe = STATIONS["safe_zone"]
    safe_x = float(safe["x_m"])
    safe_y = float(safe["y_m"])

    for station_key, station in STATIONS.items():
        fixture = station.get("fixture")
        if not isinstance(fixture, dict):
            continue
        yaw = math.radians(float(station.get("yaw_deg", 0.0)))
        local_x = float(fixture["offset_x_m"])
        local_y = float(fixture["offset_y_m"])
        fixture_dx = math.cos(yaw) * local_x - math.sin(yaw) * local_y
        fixture_dy = math.sin(yaw) * local_x + math.cos(yaw) * local_y
        safe_dx = safe_x - float(station["x_m"])
        safe_dy = safe_y - float(station["y_m"])

        assert fixture_dx * safe_dx + fixture_dy * safe_dy <= 0.0, station_key


def test_pickup_sample_is_visible_above_fixture_without_its_own_collision() -> None:
    model = swg.build_sdf(scenario="lab_semantic").getroot().find("model")
    assert model is not None
    pickup = model.find("link[@name='pickup_station']")
    assert pickup is not None
    visuals = {visual.attrib["name"]: visual for visual in pickup.findall("visual")}

    assert {"pickup_tray", "sample_box", "sample_vial", "sample_vial_cap"} <= set(
        visuals
    )
    tray_z = float(visuals["pickup_tray"].findtext("pose", "0 0 0").split()[2])
    vial_z = float(visuals["sample_vial"].findtext("pose", "0 0 0").split()[2])
    assert vial_z > tray_z
    assert [collision.attrib["name"] for collision in pickup.findall("collision")] == [
        "physical_fixture"
    ]


def test_button_face_and_approach_goal_point_toward_laboratory_interior() -> None:
    button = INTERACTABLE_OBJECTS["button_red"]
    yaw = math.radians(float(button["yaw_deg"]))
    # The plunger protrudes from local +Y in the generated model.
    normal = (-math.sin(yaw), math.cos(yaw))
    to_center = (-float(button["x_m"]), -float(button["y_m"]))
    center_norm = math.hypot(*to_center)
    assert (normal[0] * to_center[0] + normal[1] * to_center[1]) / center_norm > 0.95

    goal = button["approach_goal"]
    to_goal = (
        float(goal["x_m"]) - float(button["x_m"]),
        float(goal["y_m"]) - float(button["y_m"]),
    )
    assert normal[0] * to_goal[0] + normal[1] * to_goal[1] > 0.0

    button_model = swg.build_interactable_sdf("button_red", button).getroot()
    link = button_model.find("model/link")
    assert link is not None
    assert float(link.findtext("pose", "0 0 0 0 0 0").split()[5]) == pytest.approx(yaw)


def test_lab_obstacles_is_an_open_slalom_not_overlapping_clutter() -> None:
    _definition, _stations, _interactables, obstacles = scenario_visual_catalog(
        "lab_obstacles"
    )
    assert {item["short_label"] for item in obstacles} == {
        "OBS-A",
        "OBS-B",
        "CIEGA",
        "PASILLO",
        "PASO-S",
    }
    assert all(item.get("kind") == "maze_wall" for item in obstacles)
    assert len({item.get("maze_role") for item in obstacles}) == len(obstacles)

    horizontal = [item for item in obstacles if float(item["sx"]) > float(item["sy"])]
    vertical = [item for item in obstacles if float(item["sy"]) > float(item["sx"])]
    assert len(horizontal) == 3
    assert len(vertical) == 2
    assert [
        float(item["y_m"]) for item in sorted(horizontal, key=lambda x: x["y_m"])
    ] == [-0.68, 0.75, 1.90]

    for item in horizontal:
        left_gap = (
            float(item["x_m"]) - float(item["sx"]) / 2 - float(GEOFENCE_BOUNDS["min_x"])
        )
        right_gap = float(GEOFENCE_BOUNDS["max_x"]) - (
            float(item["x_m"]) + float(item["sx"]) / 2
        )
        assert max(left_gap, right_gap) >= 1.0

    for index, first in enumerate(obstacles):
        for second in obstacles[index + 1 :]:
            overlap_x = (
                abs(float(first["x_m"]) - float(second["x_m"]))
                < (float(first["sx"]) + float(second["sx"])) / 2
            )
            overlap_y = (
                abs(float(first["y_m"]) - float(second["y_m"]))
                < (float(first["sy"]) + float(second["sy"])) / 2
            )
            assert not (overlap_x and overlap_y), (
                first["short_label"],
                second["short_label"],
            )
