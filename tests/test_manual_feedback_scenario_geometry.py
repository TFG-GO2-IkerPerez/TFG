"""Regression contracts extracted from the manual simulation audit.

The simulation publishes a compact semantic catalog.  These checks keep its
spoken destinations, generated map geometry and movable-object approach goals
aligned with the Nav2 keepout envelope used at runtime.
"""

from __future__ import annotations

import math

import pytest

from mock_hw.sim_catalog import (
    DISCOVERY_SLOTS,
    INTERACTABLE_OBJECTS,
    MARKER_GOALS,
    SCENARIOS,
    SEMANTIC_OBSTACLES,
    STATIONS,
    build_discovery_interactables,
    scenario_visual_catalog,
)


# tools/generate_keepout_mask.py, with the physical wall and Nav2 goal margin.
NAV2_GOAL_ENVELOPE = (-2.22, 2.27, -1.77, 2.37)
GOAL_CLEARANCE_M = 0.43

FULL_CAPABILITY_STATIONS = set(STATIONS)


def _goal(item: dict[str, object]) -> tuple[float, float]:
    raw = item.get("approach_goal", item)
    assert isinstance(raw, dict), item
    return float(raw["x_m"]), float(raw["y_m"])


def _rectangle_clearance(x_m: float, y_m: float, obstacle: dict[str, object]) -> float:
    dx = max(abs(x_m - float(obstacle["x_m"])) - float(obstacle["sx"]) / 2, 0.0)
    dy = max(abs(y_m - float(obstacle["y_m"])) - float(obstacle["sy"]) / 2, 0.0)
    return math.hypot(dx, dy)


def _assert_inside_nav2_envelope(name: str, point: tuple[float, float]) -> None:
    x_m, y_m = point
    min_x, max_x, min_y, max_y = NAV2_GOAL_ENVELOPE
    assert min_x <= x_m <= max_x, (name, point)
    assert min_y <= y_m <= max_y, (name, point)


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_every_published_goal_stays_inside_the_real_nav2_envelope(
    scenario: str,
) -> None:
    _definition, stations, interactables, obstacles = scenario_visual_catalog(scenario)

    for key, station in stations.items():
        _assert_inside_nav2_envelope(f"{scenario}:station:{key}", _goal(station))
        marker_id = station.get("marker_id")
        if marker_id is not None:
            _assert_inside_nav2_envelope(
                f"{scenario}:marker:{marker_id}",
                _goal(MARKER_GOALS[str(marker_id)]),
            )
    for key, item in interactables.items():
        _assert_inside_nav2_envelope(f"{scenario}:object:{key}", _goal(item))

    for obstacle in obstacles:
        for key, station in stations.items():
            assert (
                _rectangle_clearance(*_goal(station), obstacle) >= GOAL_CLEARANCE_M
            ), (
                scenario,
                key,
                obstacle["short_label"],
            )
        for key, item in interactables.items():
            assert _rectangle_clearance(*_goal(item), obstacle) >= GOAL_CLEARANCE_M, (
                scenario,
                key,
                obstacle["short_label"],
            )


def test_semantic_and_office_expose_the_complete_destination_contract() -> None:
    for scenario in ("lab_semantic", "lab_office"):
        _definition, stations, interactables, _obstacles = scenario_visual_catalog(
            scenario
        )
        assert set(stations) == FULL_CAPABILITY_STATIONS
        assert set(interactables) == set(INTERACTABLE_OBJECTS)
        assert {
            str(station["marker_id"])
            for station in stations.values()
            if station.get("marker_id")
        } == {
            "1",
            "5",
            "7",
            "23",
            "31",
            "32",
            "40",
        }


def test_obstacle_and_stress_courses_use_wide_non_overlapping_serpentine_walls() -> (
    None
):
    expected_walls = {"OBS-A", "OBS-B", "CIEGA", "PASILLO", "PASO-S"}
    for scenario in ("lab_obstacles", "lab_stress"):
        _definition, _stations, _interactables, obstacles = scenario_visual_catalog(
            scenario
        )
        walls = [item for item in obstacles if item["short_label"] in expected_walls]
        assert {item["short_label"] for item in walls} == expected_walls
        horizontal = [item for item in walls if float(item["sx"]) > float(item["sy"])]
        vertical = [item for item in walls if float(item["sy"]) > float(item["sx"])]
        assert len(horizontal) == 3
        assert len(vertical) == 2
        assert all(
            max(
                float(item["x_m"]) - float(item["sx"]) / 2 + 2.7,
                2.75 - (float(item["x_m"]) + float(item["sx"]) / 2),
            )
            >= 1.0
            for item in horizontal
        )
        for index, first in enumerate(walls):
            for second in walls[index + 1 :]:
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


@pytest.mark.parametrize("seed", (0, 42, 63))
def test_discovery_slots_keep_each_dynamic_approach_goal_in_nav2_space(
    seed: int,
) -> None:
    interactables = build_discovery_interactables(seed=seed)
    assert {item["discovery"]["slot_id"] for item in interactables.values()} <= {
        slot["slot_id"] for slot in DISCOVERY_SLOTS
    }
    for key, item in interactables.items():
        _assert_inside_nav2_envelope(f"discovery:{seed}:{key}", _goal(item))


def test_catalogue_obstacles_are_uniquely_named() -> None:
    labels = [str(item["short_label"]) for item in SEMANTIC_OBSTACLES]
    assert len(labels) == len(set(labels))


def test_interaction_poses_leave_real_contact_and_push_clearance() -> None:
    bottle = INTERACTABLE_OBJECTS["bottle_green"]
    ball = INTERACTABLE_OBJECTS["ball_orange"]
    button = INTERACTABLE_OBJECTS["button_red"]

    for key, item in (("bottle", bottle), ("ball", ball), ("button", button)):
        goal_x, goal_y = _goal(item)
        distance = math.hypot(float(item["x_m"]) - goal_x, float(item["y_m"]) - goal_y)
        assert distance >= 0.60, (key, distance)

    assert float(ball["push_clearance_m"]) >= 3 * 0.40
    ball_x, ball_y = float(ball["x_m"]), float(ball["y_m"])
    assert min(ball_x + 2.7, 2.75 - ball_x, ball_y + 2.25, 2.85 - ball_y) >= float(
        ball["push_clearance_m"]
    )

    yaw = math.radians(float(button["yaw_deg"]))
    normal = (-math.sin(yaw), math.cos(yaw))
    toward_lab = (-float(button["x_m"]), -float(button["y_m"]))
    assert normal[0] * toward_lab[0] + normal[1] * toward_lab[1] > 0.0


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_manifest_catalogue_never_declares_invisible_or_semantically_missing_entities(
    scenario: str,
) -> None:
    definition, stations, interactables, obstacles = scenario_visual_catalog(scenario)
    assert set(stations) == set(definition["station_keys"])
    if scenario != "lab_discovery":
        assert set(interactables) == set(definition["interactable_keys"])
    assert {str(item["short_label"]) for item in obstacles} == set(
        definition["obstacle_short_labels"]
    )
    for station in stations.values():
        marker_id = station.get("marker_id")
        if marker_id is not None:
            assert str(marker_id) in MARKER_GOALS
