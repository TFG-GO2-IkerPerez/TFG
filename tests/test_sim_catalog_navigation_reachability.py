"""Contract tests for every published simulation navigation objective."""

from __future__ import annotations

import importlib.util
import heapq
import math
from dataclasses import dataclass
from pathlib import Path

import pytest

from mock_hw.environment_discovery import (
    affordances_for_object,
    build_detection_inventory,
    catalog_allows_interaction,
)
from mock_hw.sim_catalog import (
    DISCOVERY_INITIAL_POSE,
    DISCOVERY_SLOTS,
    DISCOVERY_SUPPORTED_CLASSES,
    GEOFENCE_BOUNDS,
    INTERACTABLE_OBJECTS,
    MARKER_GOALS,
    ROUTES,
    SCENARIOS,
    point_inside_geofence,
    scenario_visual_catalog,
)
from mock_hw.simulation_interaction import translation_path_has_clearance
import sim_world_generator as swg

REPO_ROOT = Path(__file__).resolve().parents[1]
NAV2_PARAMS = REPO_ROOT / "config" / "nav2" / "nav2_params_tfg.yaml"
KEEP_OUT_GENERATOR = REPO_ROOT / "tools" / "generate_keepout_mask.py"
COMMITTED_KEEP_OUT_YAML = (
    REPO_ROOT / "config" / "maps" / "tfg_semantic_demo_keepout.yaml"
)

# Nav2 uses 0.38 m inflation. A further 5 cm absorbs map rasterization and
# avoids publishing goals on the edge of a cost gradient.
NAV_GOAL_CLEARANCE_M = 0.43
ROBOT_RADIUS_M = 0.22
GRID_RASTER_MARGIN_M = 0.03
PHYSICAL_WALL_HALF_THICKNESS_M = 0.05
MOVEMENT_AFFORDANCES = {
    "approach",
    "push_object",
    "grasp_object",
    "press_button",
    "hold_if_d1_validated",
}
REQUIRED_OBJECT_CLASSES = set(DISCOVERY_SUPPORTED_CLASSES)


@dataclass(frozen=True)
class OccupancyGrid:
    width: int
    height: int
    resolution: float
    origin_x: float
    origin_y: float
    pixels: bytes

    def world_to_cell(self, x_m: float, y_m: float) -> tuple[int, int]:
        return (
            int((x_m - self.origin_x) / self.resolution),
            int((y_m - self.origin_y) / self.resolution),
        )

    def cell_center(self, cell: tuple[int, int]) -> tuple[float, float]:
        col, row_from_bottom = cell
        return (
            self.origin_x + (col + 0.5) * self.resolution,
            self.origin_y + (row_from_bottom + 0.5) * self.resolution,
        )

    def pixel(self, cell: tuple[int, int]) -> int:
        col, row_from_bottom = cell
        row_from_top = self.height - 1 - row_from_bottom
        return self.pixels[row_from_top * self.width + col]

    def contains(self, cell: tuple[int, int]) -> bool:
        col, row_from_bottom = cell
        return 0 <= col < self.width and 0 <= row_from_bottom < self.height


def _read_map_yaml(path: Path) -> tuple[float, float, float, Path]:
    metadata: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            metadata[key.strip()] = value.strip()
    origin = [float(value) for value in metadata["origin"].strip("[]").split(",")]
    return (
        float(metadata["resolution"]),
        origin[0],
        origin[1],
        path.parent / metadata["image"],
    )


def _read_pgm(path: Path) -> tuple[int, int, bytes]:
    data = path.read_bytes()
    tokens: list[bytes] = []
    cursor = 0
    while len(tokens) < 4:
        while cursor < len(data) and data[cursor : cursor + 1].isspace():
            cursor += 1
        if data[cursor : cursor + 1] == b"#":
            cursor = data.index(b"\n", cursor) + 1
            continue
        end = cursor
        while end < len(data) and not data[end : end + 1].isspace():
            end += 1
        tokens.append(data[cursor:end])
        cursor = end

    assert tokens[0] == b"P5", path
    assert tokens[3] == b"255", path
    cursor += 2 if data[cursor : cursor + 2] == b"\r\n" else 1
    width, height = int(tokens[1]), int(tokens[2])
    pixels = data[cursor:]
    assert len(pixels) == width * height, path
    return width, height, pixels


def _load_grid(yaml_path: Path) -> OccupancyGrid:
    resolution, origin_x, origin_y, image_path = _read_map_yaml(yaml_path)
    width, height, pixels = _read_pgm(image_path)
    return OccupancyGrid(
        width=width,
        height=height,
        resolution=resolution,
        origin_x=origin_x,
        origin_y=origin_y,
        pixels=pixels,
    )


def _load_keepout_bounds() -> tuple[tuple[float, float], tuple[float, float]]:
    spec = importlib.util.spec_from_file_location("tfg_keepout", KEEP_OUT_GENERATOR)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return tuple(module.GEOFENCE_X), tuple(module.GEOFENCE_Y)


def _goal(item: dict[str, object]) -> dict[str, float]:
    raw = item.get("approach_goal", item)
    assert isinstance(raw, dict), item
    return {axis: float(raw[axis]) for axis in ("x_m", "y_m", "yaw_deg")}


def _rectangle_clearance(x_m: float, y_m: float, obstacle: dict[str, object]) -> float:
    dx = max(abs(x_m - float(obstacle["x_m"])) - float(obstacle["sx"]) / 2, 0.0)
    dy = max(abs(y_m - float(obstacle["y_m"])) - float(obstacle["sy"]) / 2, 0.0)
    return math.hypot(dx, dy)


def _object_blocker(key: str, item: dict[str, object]) -> dict[str, object]:
    collision = item.get("collision")
    assert isinstance(collision, tuple) and len(collision) >= 2, key
    return {
        "short_label": key,
        "x_m": float(item["x_m"]),
        "y_m": float(item["y_m"]),
        "sx": float(collision[0]),
        "sy": float(collision[1]),
    }


def _assert_same_grid_geometry(left: OccupancyGrid, right: OccupancyGrid) -> None:
    assert (left.width, left.height) == (right.width, right.height)
    assert left.resolution == pytest.approx(right.resolution)
    assert left.origin_x == pytest.approx(right.origin_x)
    assert left.origin_y == pytest.approx(right.origin_y)


def _inflate_cells(
    grid: OccupancyGrid,
    occupied: set[tuple[int, int]],
    clearance_m: float,
) -> set[tuple[int, int]]:
    radius_cells = math.ceil(clearance_m / grid.resolution)
    offsets = [
        (dx, dy)
        for dx in range(-radius_cells, radius_cells + 1)
        for dy in range(-radius_cells, radius_cells + 1)
        if math.hypot(dx * grid.resolution, dy * grid.resolution) <= clearance_m + 1e-9
    ]
    inflated: set[tuple[int, int]] = set()
    for col, row_from_bottom in occupied:
        for dx, dy in offsets:
            candidate = (col + dx, row_from_bottom + dy)
            if grid.contains(candidate):
                inflated.add(candidate)
    return inflated


def _add_dynamic_blockers(
    grid: OccupancyGrid,
    blocked: set[tuple[int, int]],
    blockers: list[dict[str, object]],
    *,
    clearance_m: float = ROBOT_RADIUS_M + GRID_RASTER_MARGIN_M,
) -> None:
    for blocker in blockers:
        half_x = float(blocker["sx"]) / 2 + clearance_m
        half_y = float(blocker["sy"]) / 2 + clearance_m
        center_x = float(blocker["x_m"])
        center_y = float(blocker["y_m"])
        min_cell = grid.world_to_cell(center_x - half_x, center_y - half_y)
        max_cell = grid.world_to_cell(center_x + half_x, center_y + half_y)
        for col in range(max(0, min_cell[0]), min(grid.width - 1, max_cell[0]) + 1):
            for row in range(
                max(0, min_cell[1]), min(grid.height - 1, max_cell[1]) + 1
            ):
                x_m, y_m = grid.cell_center((col, row))
                if _rectangle_clearance(x_m, y_m, blocker) <= clearance_m:
                    blocked.add((col, row))


def _build_navigation_grid(
    tmp_path: Path,
    scenario: str,
    dynamic_blockers: list[dict[str, object]],
    *,
    clearance_m: float = ROBOT_RADIUS_M + GRID_RASTER_MARGIN_M,
) -> tuple[OccupancyGrid, set[tuple[int, int]]]:
    map_dir = tmp_path / scenario
    swg.write_map(map_dir, scenario=scenario)
    static_grid = _load_grid(map_dir / "tfg_semantic_demo.yaml")
    keepout_grid = _load_grid(COMMITTED_KEEP_OUT_YAML)
    _assert_same_grid_geometry(static_grid, keepout_grid)

    occupied = {
        (col, row)
        for col in range(static_grid.width)
        for row in range(static_grid.height)
        if static_grid.pixel((col, row)) == 0 or keepout_grid.pixel((col, row)) == 0
    }
    blocked = _inflate_cells(
        static_grid,
        occupied,
        clearance_m,
    )
    _add_dynamic_blockers(
        static_grid,
        blocked,
        dynamic_blockers,
        clearance_m=clearance_m,
    )
    return static_grid, blocked


def _astar_reachable(
    grid: OccupancyGrid,
    blocked: set[tuple[int, int]],
    start_goal: dict[str, float],
    end_goal: dict[str, float],
) -> bool:
    start = grid.world_to_cell(start_goal["x_m"], start_goal["y_m"])
    end = grid.world_to_cell(end_goal["x_m"], end_goal["y_m"])
    if not grid.contains(start) or not grid.contains(end):
        return False
    if start in blocked or end in blocked:
        return False
    if start == end:
        return True

    diagonal_cost = math.sqrt(2.0)

    def heuristic(cell: tuple[int, int]) -> float:
        dx = abs(cell[0] - end[0])
        dy = abs(cell[1] - end[1])
        return max(dx, dy) + (diagonal_cost - 1.0) * min(dx, dy)

    frontier: list[tuple[float, float, int, int]] = [
        (heuristic(start), 0.0, start[0], start[1])
    ]
    best_cost = {start: 0.0}
    while frontier:
        _estimated_total, cost, col, row = heapq.heappop(frontier)
        current = (col, row)
        if cost > best_cost.get(current, math.inf):
            continue
        if current == end:
            return True
        for dx, dy in (
            (-1, -1),
            (-1, 0),
            (-1, 1),
            (0, -1),
            (0, 1),
            (1, -1),
            (1, 0),
            (1, 1),
        ):
            neighbor = (col + dx, row + dy)
            if not grid.contains(neighbor) or neighbor in blocked:
                continue
            if dx and dy and ((col + dx, row) in blocked or (col, row + dy) in blocked):
                continue
            next_cost = cost + (diagonal_cost if dx and dy else 1.0)
            if next_cost + 1e-9 >= best_cost.get(neighbor, math.inf):
                continue
            best_cost[neighbor] = next_cost
            heapq.heappush(
                frontier,
                (
                    next_cost + heuristic(neighbor),
                    next_cost,
                    neighbor[0],
                    neighbor[1],
                ),
            )
    return False


def _assert_goal_chain_is_reachable(
    grid: OccupancyGrid,
    blocked: set[tuple[int, int]],
    targets: list[tuple[str, dict[str, float]]],
) -> None:
    previous_name = "initial_pose"
    previous_goal = _goal(DISCOVERY_INITIAL_POSE)
    for name, goal in targets:
        assert _astar_reachable(grid, blocked, previous_goal, goal), (
            f"no grid/A* path from {previous_name} to {name}: "
            f"{previous_goal} -> {goal}"
        )
        previous_name = name
        previous_goal = goal


def _scenario_targets(
    stations: dict[str, dict[str, object]],
    interactables: dict[str, dict[str, object]],
) -> list[tuple[str, dict[str, float]]]:
    targets: list[tuple[str, dict[str, float]]] = []
    for key, station in stations.items():
        targets.append((f"station:{key}", _goal(station)))
        marker_id = station.get("marker_id")
        if marker_id is not None:
            targets.append((f"marker:{marker_id}", _goal(MARKER_GOALS[str(marker_id)])))
    for key, item in interactables.items():
        affordances = set(affordances_for_object(str(item["object_class"])))
        if affordances & MOVEMENT_AFFORDANCES:
            targets.append((f"object:{key}", _goal(item)))
    return targets


def _assert_goal_is_navigable(
    name: str,
    goal: dict[str, float],
    blockers: list[dict[str, object]],
) -> None:
    x_m, y_m = goal["x_m"], goal["y_m"]
    assert point_inside_geofence(x_m, y_m), name

    keepout_x, keepout_y = _load_keepout_bounds()
    for lower, upper, value, axis in (
        (keepout_x[0], keepout_x[1], x_m, "x"),
        (keepout_y[0], keepout_y[1], y_m, "y"),
        (float(GEOFENCE_BOUNDS["min_x"]), float(GEOFENCE_BOUNDS["max_x"]), x_m, "x"),
        (float(GEOFENCE_BOUNDS["min_y"]), float(GEOFENCE_BOUNDS["max_y"]), y_m, "y"),
    ):
        inner_clearance = min(
            value - (lower + PHYSICAL_WALL_HALF_THICKNESS_M),
            (upper - PHYSICAL_WALL_HALF_THICKNESS_M) - value,
        )
        assert (
            inner_clearance >= NAV_GOAL_CLEARANCE_M
        ), f"{name}: goal too close to {axis} boundary ({inner_clearance:.3f} m)"

    for obstacle in blockers:
        clearance = _rectangle_clearance(x_m, y_m, obstacle)
        assert clearance >= NAV_GOAL_CLEARANCE_M, (
            f"{name}: goal is {clearance:.3f} m from {obstacle['short_label']}; "
            f"requires {NAV_GOAL_CLEARANCE_M:.2f} m"
        )


def test_nav2_inflation_radius_matches_reachability_margin() -> None:
    assert NAV2_PARAMS.read_text(encoding="utf-8").count("inflation_radius: 0.38") == 2
    assert NAV2_PARAMS.read_text(encoding="utf-8").count("robot_radius: 0.22") == 2


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_every_visible_station_and_object_goal_is_navigable(scenario: str) -> None:
    _definition, stations, interactables, obstacles = scenario_visual_catalog(scenario)
    blockers = [
        *obstacles,
        *[_object_blocker(key, item) for key, item in interactables.items()],
    ]

    for key, station in stations.items():
        _assert_goal_is_navigable(key, _goal(station), blockers)
        marker_id = station.get("marker_id")
        if marker_id is not None:
            _assert_goal_is_navigable(
                f"marker:{marker_id}", _goal(MARKER_GOALS[str(marker_id)]), blockers
            )

    for key, item in interactables.items():
        affordances = set(affordances_for_object(str(item["object_class"])))
        if affordances & MOVEMENT_AFFORDANCES:
            _assert_goal_is_navigable(key, _goal(item), blockers)


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_every_visible_goal_is_reachable_as_a_chain_on_generated_map(
    scenario: str,
    tmp_path: Path,
) -> None:
    _definition, stations, interactables, _obstacles = scenario_visual_catalog(scenario)
    dynamic_blockers = [
        _object_blocker(key, item) for key, item in interactables.items()
    ]
    grid, blocked = _build_navigation_grid(tmp_path, scenario, dynamic_blockers)
    _assert_goal_chain_is_reachable(
        grid,
        blocked,
        _scenario_targets(stations, interactables),
    )


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_every_visible_station_retains_a_route_back_to_safe_zone(
    scenario: str,
    tmp_path: Path,
) -> None:
    _definition, stations, interactables, _obstacles = scenario_visual_catalog(scenario)
    if "safe_zone" not in stations:
        pytest.fail(f"{scenario} does not expose the mandatory safe zone")

    dynamic_blockers = [
        _object_blocker(key, item) for key, item in interactables.items()
    ]
    grid, blocked = _build_navigation_grid(tmp_path, scenario, dynamic_blockers)
    safe_goal = _goal(stations["safe_zone"])
    for station_key, station in stations.items():
        assert _astar_reachable(
            grid,
            blocked,
            _goal(station),
            safe_goal,
        ), f"{scenario}:{station_key} has no route back to safe_zone"


def test_discovery_motion_affordances_publish_executable_goals_for_all_slots(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_MIN_OBJECTS", "12")
    monkeypatch.setenv("TFG_DISCOVERY_MAX_OBJECTS", "12")

    grid, static_blocked = _build_navigation_grid(tmp_path, "lab_discovery", [])
    seen_classes: set[str] = set()
    seen_class_slots: set[tuple[str, str]] = set()
    for seed in range(64):
        monkeypatch.setenv("TFG_DISCOVERY_SEED", str(seed))
        _definition, stations, interactables, obstacles = scenario_visual_catalog(
            "lab_discovery"
        )
        blockers = [
            *obstacles,
            *[_object_blocker(key, item) for key, item in interactables.items()],
        ]
        detections = {
            item.object_id: item for item in build_detection_inventory(interactables)
        }

        for key, station in stations.items():
            _assert_goal_is_navigable(key, _goal(station), blockers)
            marker_id = station.get("marker_id")
            if marker_id is not None:
                _assert_goal_is_navigable(
                    f"marker:{marker_id}",
                    _goal(MARKER_GOALS[str(marker_id)]),
                    blockers,
                )

        for key, item in interactables.items():
            affordances = set(affordances_for_object(str(item["object_class"])))
            if not affordances & MOVEMENT_AFFORDANCES:
                continue
            assert "approach" in affordances, key
            assert catalog_allows_interaction("approach", item), key
            assert detections[key].approach_goal == _goal(item), key
            _assert_goal_is_navigable(key, _goal(item), blockers)
            object_class = str(item["object_class"])
            seen_classes.add(object_class)
            seen_class_slots.add((object_class, str(item["discovery"]["slot_id"])))

        grid_blocked = set(static_blocked)
        _add_dynamic_blockers(
            grid,
            grid_blocked,
            [_object_blocker(key, item) for key, item in interactables.items()],
        )
        _assert_goal_chain_is_reachable(
            grid,
            grid_blocked,
            _scenario_targets(stations, interactables),
        )

    assert REQUIRED_OBJECT_CLASSES <= seen_classes
    expected_class_slots = {
        (object_class, str(slot["slot_id"]))
        for object_class in REQUIRED_OBJECT_CLASSES
        for slot in DISCOVERY_SLOTS
    }
    assert expected_class_slots <= seen_class_slots


def test_discovery_eight_object_profile_keeps_legacy_octants_and_reachability(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_MIN_OBJECTS", "8")
    monkeypatch.setenv("TFG_DISCOVERY_MAX_OBJECTS", "8")
    grid, static_blocked = _build_navigation_grid(tmp_path, "lab_discovery", [])

    for seed in (0, 1, 42, 63):
        monkeypatch.setenv("TFG_DISCOVERY_SEED", str(seed))
        _definition, stations, interactables, _obstacles = scenario_visual_catalog(
            "lab_discovery"
        )
        assert len(interactables) == 8
        assert {
            str(item["discovery"]["slot_id"]) for item in interactables.values()
        } == {str(slot["slot_id"]) for slot in DISCOVERY_SLOTS[:8]}
        assert (
            sum(item["object_class"] == "ball" for item in interactables.values()) == 2
        )

        blocked = set(static_blocked)
        _add_dynamic_blockers(
            grid,
            blocked,
            [_object_blocker(key, item) for key, item in interactables.items()],
        )
        _assert_goal_chain_is_reachable(
            grid,
            blocked,
            _scenario_targets(stations, interactables),
        )


def test_office_goal_chain_remains_reachable_with_wide_corridor_margin(
    tmp_path: Path,
) -> None:
    _definition, stations, interactables, _obstacles = scenario_visual_catalog(
        "lab_office"
    )
    dynamic_blockers = [
        _object_blocker(key, item) for key, item in interactables.items()
    ]
    # 0.35 m para el centro de la base deja 0.13 m adicionales sobre su radio
    # nominal. Si el mobiliario estrecha un corredor, esta cadena deja de pasar.
    grid, blocked = _build_navigation_grid(
        tmp_path,
        "lab_office",
        dynamic_blockers,
        clearance_m=0.35,
    )
    _assert_goal_chain_is_reachable(
        grid,
        blocked,
        _scenario_targets(stations, interactables),
    )


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_every_visible_ball_retains_its_canonical_push_corridor(
    scenario: str,
) -> None:
    _definition, _stations, interactables, obstacles = scenario_visual_catalog(scenario)
    ball = interactables.get("ball_orange")
    if ball is None:
        return

    approach = ball["approach_goal"]
    object_x = float(ball["x_m"])
    object_y = float(ball["y_m"])
    dx = object_x - float(approach["x_m"])
    dy = object_y - float(approach["y_m"])
    norm = math.hypot(dx, dy)
    assert norm > 0.0
    translation = (0.42 * dx / norm, 0.42 * dy / norm)

    footprints: list[tuple[float, float, float]] = []
    for key, item in interactables.items():
        if key == "ball_orange":
            continue
        collision = item["collision"]
        footprints.append(
            (
                float(item["x_m"]),
                float(item["y_m"]),
                max(float(collision[0]), float(collision[1])) / 2.0,
            )
        )
    footprints.extend(
        (
            float(obstacle["x_m"]),
            float(obstacle["y_m"]),
            max(float(obstacle["sx"]), float(obstacle["sy"])) / 2.0,
        )
        for obstacle in obstacles
    )

    assert translation_path_has_clearance(
        (object_x, object_y),
        translation,
        tuple(footprints),
        min_clearance_m=0.12,
    ), f"{scenario}: canonical ball push corridor is blocked"


def test_guided_object_route_uses_canonical_targets_and_real_nav_goals() -> None:
    route_targets = set()
    for step in ROUTES["guided_objects"]:
        target_name = str(step["target_name"])
        target = INTERACTABLE_OBJECTS[target_name]
        route_targets.add(target_name)
        assert step["object_class"] == target["object_class"]
        assert _goal(step) == _goal(target)
        assert any(option.get("command") for option in step["guided_options"])
        for scenario in ("lab_semantic", "lab_office", "lab_stress"):
            _definition, _stations, interactables, obstacles = scenario_visual_catalog(
                scenario
            )
            if target_name not in interactables:
                continue
            blockers = [
                *obstacles,
                *[_object_blocker(key, item) for key, item in interactables.items()],
            ]
            _assert_goal_is_navigable(
                f"{scenario}:guided:{target_name}", _goal(step), blockers
            )

    assert route_targets == set(INTERACTABLE_OBJECTS)
    for scenario in ("lab_semantic", "lab_office"):
        _definition, _stations, interactables, _obstacles = scenario_visual_catalog(
            scenario
        )
        assert route_targets <= set(
            interactables
        ), f"{scenario} must expose every guided-object route target"


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_active_route_waypoints_keep_clear_corridors_to_safe_zone(
    scenario: str,
    tmp_path: Path,
) -> None:
    """Every active route/exploration/patrol waypoint must reach SAFE.

    Route markers, checkpoints and floor zones are goals only; physical scenario
    obstacles and interactables are the only blockers. A route around an obstacle
    is valid; requiring a straight line would reject the obstacle-course maps.
    """
    _definition, stations, interactables, _obstacles = scenario_visual_catalog(scenario)
    safe_goal = _goal(stations["safe_zone"])
    dynamic_blockers = [
        _object_blocker(key, item) for key, item in interactables.items()
    ]
    grid, blocked = _build_navigation_grid(tmp_path, scenario, dynamic_blockers)
    active_goals = {
        (round(goal["x_m"], 6), round(goal["y_m"], 6))
        for _name, goal in _scenario_targets(stations, interactables)
    }

    for route_name, steps in ROUTES.items():
        if route_name == "guided_objects":
            continue
        for index, step in enumerate(steps):
            waypoint = _goal(step)
            waypoint_key = (round(waypoint["x_m"], 6), round(waypoint["y_m"], 6))
            if waypoint_key not in active_goals or waypoint_key == (
                round(safe_goal["x_m"], 6),
                round(safe_goal["y_m"], 6),
            ):
                continue
            assert _astar_reachable(grid, blocked, waypoint, safe_goal), (
                f"{scenario}:{route_name}[{index}] cannot recover "
                f"{waypoint} -> {safe_goal}"
            )
