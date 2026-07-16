from __future__ import annotations

import json
from pathlib import Path
from xml.etree import ElementTree as ET

import math

import pytest
from mock_hw.sim_catalog import (
    DISCOVERY_BASES,
    DISCOVERY_DEFAULT_MAX_OBJECTS,
    DISCOVERY_DEFAULT_MIN_OBJECTS,
    INTERACTABLE_OBJECTS,
    MARKER_GOALS,
    SAFE_ZONE_FALLBACKS,
    SCENARIOS,
    SEMANTIC_OBSTACLES,
    STATIONS,
    point_inside_geofence,
    scenario_visual_catalog,
)
from mock_hw.turtlebot_sim_adapter import RVIZ_LABEL_STYLES, _compact_label
from mock_hw.turtlebot_sim_adapter import _goal_float
import sim_world_generator as swg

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
        "lab_discovery",
        "lab_stress",
    }

    _, basic_stations, basic_interactables, basic_obstacles = scenario_visual_catalog(
        "lab_basic"
    )
    _, interaction_stations, interaction_interactables, _ = scenario_visual_catalog(
        "lab_interaction"
    )
    _, _, _, semantic_obstacles = scenario_visual_catalog("lab_semantic")
    _, _, _, obstacle_course = scenario_visual_catalog("lab_obstacles")
    (
        discovery_definition,
        discovery_stations,
        discovery_interactables,
        discovery_obstacles,
    ) = scenario_visual_catalog("lab_discovery")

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
    assert [item["short_label"] for item in semantic_obstacles] == ["RECOVERY"]
    assert len(obstacle_course) == 5
    assert discovery_definition["physical_boundary"] is True
    assert set(discovery_stations) == {"safe_zone", "checkpoint_32", "yellow_target"}
    assert (
        DISCOVERY_DEFAULT_MIN_OBJECTS
        <= len(discovery_interactables)
        <= DISCOVERY_DEFAULT_MAX_OBJECTS
    )
    assert {item["object_class"] for item in discovery_interactables.values()} >= {
        "ball",
        "bottle",
        "box",
        "button",
    }
    assert discovery_obstacles == []

    with pytest.raises(ValueError, match="Escenario no soportado"):
        scenario_visual_catalog("unknown")


def test_lab_discovery_objects_are_seeded_and_inside_geofence(monkeypatch) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "77")
    _, _, first, _ = scenario_visual_catalog("lab_discovery")
    _, _, second, _ = scenario_visual_catalog("lab_discovery")

    assert first == second
    assert DISCOVERY_DEFAULT_MIN_OBJECTS <= len(first) <= DISCOVERY_DEFAULT_MAX_OBJECTS
    assert {item["object_class"] for item in first.values()} >= {
        "ball",
        "bottle",
        "box",
        "button",
    }

    for key, item in first.items():
        assert item["discovery"]["requires_perception"] is True, key
        assert point_inside_geofence(float(item["x_m"]), float(item["y_m"])), key
        # Las personas no exponen approach_goal (no son objetivo fisico). El resto
        # de objetos si: cuando exista, debe caer dentro del geofence.
        goal = item.get("approach_goal")
        if goal:
            assert point_inside_geofence(float(goal["x_m"]), float(goal["y_m"])), key


def test_discovery_factory_renders_extended_object_classes() -> None:
    # Toda base de descubrimiento debe renderizarse como SDF (visuales con
    # geometria + material y una colision unica de caja) sin lanzar ValueError.
    # El catalogo/escena lo mantiene Codex y puede crecer (p.ej. cup, person), por
    # lo que NO fijamos el set exacto: solo exigimos que incluya las clases que
    # introduje (Task A) y que cada base sea renderizable.
    classes = {base["object_class"] for base in DISCOVERY_BASES.values()}
    assert {"cone", "backpack", "chair"} <= classes
    for key, base in DISCOVERY_BASES.items():
        model = ET.Element("model")
        swg.InteractableObjectFactory(key, dict(base)).append_to(model)
        link = model.find("link")
        assert link is not None, key
        # Colision unica conservadora por objeto (caja).
        assert link.find("collision/geometry/box") is not None, key
        visuals = link.findall("visual")
        assert visuals, key
        for visual in visuals:
            assert (
                visual.find("geometry/box") is not None
                or (visual.find("geometry/cylinder") is not None)
                or (visual.find("geometry/sphere") is not None)
            ), key
            assert visual.find("material/diffuse") is not None, key
    # Guarda Task A: mis tres objetos siguen siendo composites identificables.
    for mine in ("cone_orange", "backpack_blue", "chair_gray"):
        model = ET.Element("model")
        swg.InteractableObjectFactory(mine, dict(DISCOVERY_BASES[mine])).append_to(
            model
        )
        assert len(model.find("link").findall("visual")) >= 3, mine


def test_discovery_classes_are_isolated_from_legacy_scenarios() -> None:
    # Las clases nuevas viven SOLO en lab_discovery. Nunca deben entrar en los
    # escenarios clasicos con rutas Nav2 afinadas (lab_semantic/stress/...).
    extended = {base["object_class"] for base in DISCOVERY_BASES.values()}
    assert extended.isdisjoint(
        {item["object_class"] for item in INTERACTABLE_OBJECTS.values()}
    )
    for name in SCENARIOS:
        if name == "lab_discovery":
            continue
        _definition, _stations, interactables, _obstacles = scenario_visual_catalog(
            name
        )
        classes = {item["object_class"] for item in interactables.values()}
        assert classes.isdisjoint(extended), name


def test_lab_discovery_full_sdf_never_raises_for_any_seed(monkeypatch) -> None:
    # El generador SDF debe soportar cualquier inventario por semilla: si una clase
    # nueva aparece y la fabrica no la conoce, esto fallaria con ValueError.
    monkeypatch.setenv("TFG_DISCOVERY_MIN_OBJECTS", "8")
    monkeypatch.setenv("TFG_DISCOVERY_MAX_OBJECTS", "8")
    known_classes = {item["object_class"] for item in INTERACTABLE_OBJECTS.values()} | {
        base["object_class"] for base in DISCOVERY_BASES.values()
    }
    for seed in range(12):
        monkeypatch.setenv("TFG_DISCOVERY_SEED", str(seed))
        tree = swg.build_sdf(scenario="lab_discovery")
        links = [link.get("name") for link in tree.getroot().iter("link")]
        assert any(name.startswith("interactable_") for name in links), seed
        _definition, _stations, interactables, _obstacles = scenario_visual_catalog(
            "lab_discovery"
        )
        for item in interactables.values():
            assert item["object_class"] in known_classes, item["object_class"]


def test_lab_discovery_boundary_matches_static_map_and_keeps_discovery_dynamic(
    monkeypatch, tmp_path
) -> None:
    """AMCL's static perimeter must be the same collidable, laser-visible SDF wall."""
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")
    monkeypatch.setenv("TFG_DISCOVERY_MIN_OBJECTS", "8")
    monkeypatch.setenv("TFG_DISCOVERY_MAX_OBJECTS", "8")

    tree = swg.build_sdf(scenario="lab_discovery")
    model = tree.getroot().find("model")
    assert model is not None
    walls = {
        name: (x_m, y_m, sx_m, sy_m)
        for name, x_m, y_m, sx_m, sy_m in swg.BoundaryFactory().walls
    }

    for name, (x_m, y_m, sx_m, sy_m) in walls.items():
        link = model.find(f"link[@name='boundary_{name}']")
        assert link is not None, name
        collision_size = link.findtext("collision/geometry/box/size")
        visual_size = link.findtext("visual/geometry/box/size")
        expected_size = f"{sx_m:.3f} {sy_m:.3f} {swg.BoundaryFactory.WALL_HEIGHT_M:.3f}"
        expected_pose = (
            f"{x_m:.3f} {y_m:.3f} " f"{swg.BoundaryFactory.WALL_HEIGHT_M / 2:.3f} 0 0 0"
        )
        assert collision_size == expected_size, name
        assert visual_size == expected_size, name
        assert link.findtext("collision/pose") == expected_pose, name
        assert link.findtext("visual/pose") == expected_pose, name
        assert link.find("collision") is not None, name

    swg.write_map(tmp_path, scenario="lab_discovery")
    metadata = json.loads((tmp_path / "tfg_semantic_demo_metadata.json").read_text())
    _magic, dimensions, _max_value, pixels = (
        (tmp_path / "tfg_semantic_demo.pgm").read_bytes().split(b"\n", 3)
    )
    width, height = (int(value) for value in dimensions.split())
    resolution = float(metadata["resolution_m"])
    bounds = metadata["bounds"]

    def pixel_at(x_m: float, y_m: float) -> int:
        col = int((x_m - float(bounds["min_x"])) / resolution)
        row_from_bottom = int((y_m - float(bounds["min_y"])) / resolution)
        return pixels[(height - 1 - row_from_bottom) * width + col]

    for name, (x_m, y_m, _sx_m, _sy_m) in walls.items():
        assert pixel_at(x_m, y_m) == 0, name

    assert pixel_at(0.0, 0.0) == 254
    object_links = {
        link.get("name")
        for link in model.findall("link")
        if (link.get("name") or "").startswith("interactable_")
    }
    assert object_links == {
        f"interactable_{name}" for name in metadata["interactable_objects"]
    }
    for name, item in metadata["interactable_objects"].items():
        link = model.find(f"link[@name='interactable_{name}']")
        assert link is not None, name
        pose = [float(value) for value in (link.findtext("pose") or "").split()]
        assert pose == pytest.approx(
            [
                float(item["x_m"]),
                float(item["y_m"]),
                0.0,
                0.0,
                0.0,
                math.radians(float(item["yaw_deg"])),
            ],
            abs=1e-6,
        ), name
        assert pixel_at(float(item["x_m"]), float(item["y_m"])) == 254, name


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


def test_object_approach_goals_do_not_collapse_onto_stations() -> None:
    # Regresion del bug box_blue(1.6,0.95) montado sobre yellow_target(1.55,0.95): el
    # punto de aproximacion de un objeto no puede caer encima de otra zona/objetivo
    # semantico, o "ir al objeto X" deja al robot sobre la zona Y.
    for okey, obj in INTERACTABLE_OBJECTS.items():
        ap = obj["approach_goal"]
        for skey, station in STATIONS.items():
            dist = math.hypot(ap["x_m"] - station["x_m"], ap["y_m"] - station["y_m"])
            assert dist >= 0.25, (okey, skey, round(dist, 3))


def test_every_station_marker_has_navigable_goal() -> None:
    # Sin marcadores huerfanos: cada marker_id declarado en una estacion tiene goal
    # en MARKER_GOALS, para que "acercate al marcador N" nunca caiga al marcador 23.
    declared = {s["marker_id"] for s in STATIONS.values() if "marker_id" in s}
    orphan = declared - set(MARKER_GOALS)
    assert orphan == set(), orphan


def test_marker_actions_reject_unknown_ids_without_silent_fallback() -> None:
    # El adaptador debe RECHAZAR un id desconocido, no ir silenciosamente al 23.
    src = ADAPTER_SOURCE
    assert 'self.marker_goals["23"]' not in src
    assert "_reject_unknown_marker" in src
    assert "_resolve_marker_goal" in src


def test_parser_zone_commands_resolve_to_real_catalog_station_coords() -> None:
    # Anti-drift COMPLETO de zonas: el parser embebe coords (duplicacion con
    # sim_catalog, justificada porque el safety_supervisor las geofence-valida ANTES
    # de ejecutar y core no debe importar mock_hw). Este test garantiza que la copia
    # NUNCA diverja del catalogo real -> cada comando de zona lleva a su estacion.
    from control_center.action_catalog import STATION_COMMANDS
    from intent_parser import RuleIntentParser

    parser = RuleIntentParser()
    for key, command in STATION_COMMANDS.items():
        station = STATIONS[key]
        params = parser.parse(command).parameters
        assert "x_m" in params and "y_m" in params, key
        assert round(float(params["x_m"]), 2) == round(float(station["x_m"]), 2), key
        assert round(float(params["y_m"]), 2) == round(float(station["y_m"]), 2), key


def _point_to_rect_clearance(
    x_m: float, y_m: float, rect: dict[str, object], *, margin_m: float = 0.0
) -> float:
    rect_x = float(rect["x_m"])
    rect_y = float(rect["y_m"])
    half_x = float(rect["sx"]) / 2.0 + margin_m
    half_y = float(rect["sy"]) / 2.0 + margin_m
    dx = max(abs(x_m - rect_x) - half_x, 0.0)
    dy = max(abs(y_m - rect_y) - half_y, 0.0)
    return (dx**2 + dy**2) ** 0.5


def _point_to_segment_clearance(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> float:
    segment_x = end[0] - start[0]
    segment_y = end[1] - start[1]
    length_squared = segment_x**2 + segment_y**2
    if length_squared == 0.0:
        return math.dist(point, start)
    projection = (
        (point[0] - start[0]) * segment_x + (point[1] - start[1]) * segment_y
    ) / length_squared
    clamped = max(0.0, min(1.0, projection))
    closest = (
        start[0] + clamped * segment_x,
        start[1] + clamped * segment_y,
    )
    return math.dist(point, closest)


def test_interactable_approach_goals_keep_nav2_clearance() -> None:
    # Las metas de "acercarse" son puntos de observacion, no puntos de contacto.
    # Nav2 usa inflation_radius=0.55 y el collision monitor frena cerca del
    # footprint frontal; si el goal queda a ~0.4 m del objeto, llega al objeto
    # correcto pero termina en recovery/no-progress. Esta prueba fija un margen
    # operativo conservador para los comandos del grafo manual y de voz.
    min_object_clearance_m = 0.7
    min_obstacle_clearance_m = 0.45

    for key, item in INTERACTABLE_OBJECTS.items():
        goal = item["approach_goal"]
        goal_x = float(goal["x_m"])
        goal_y = float(goal["y_m"])
        object_x = float(item["x_m"])
        object_y = float(item["y_m"])

        assert point_inside_geofence(goal_x, goal_y), key
        object_clearance = ((goal_x - object_x) ** 2 + (goal_y - object_y) ** 2) ** 0.5
        assert object_clearance >= min_object_clearance_m, (
            key,
            object_clearance,
        )

        for obstacle in SEMANTIC_OBSTACLES:
            clearance = _point_to_rect_clearance(goal_x, goal_y, obstacle)
            assert clearance >= min_obstacle_clearance_m, (
                key,
                obstacle["short_label"],
                clearance,
            )


def test_interactable_return_corridors_clear_other_objects() -> None:
    safe_goal = SAFE_ZONE_FALLBACKS[0]
    safe_point = (float(safe_goal["x_m"]), float(safe_goal["y_m"]))
    min_centerline_clearance_m = 0.7

    for key, item in INTERACTABLE_OBJECTS.items():
        approach = item["approach_goal"]
        approach_point = (float(approach["x_m"]), float(approach["y_m"]))
        for obstacle_key, obstacle in INTERACTABLE_OBJECTS.items():
            obstacle_point = (float(obstacle["x_m"]), float(obstacle["y_m"]))
            clearance = _point_to_segment_clearance(
                obstacle_point,
                approach_point,
                safe_point,
            )
            assert clearance >= min_centerline_clearance_m, (
                key,
                obstacle_key,
                clearance,
            )


def test_return_home_recovery_preserves_command_identity() -> None:
    assert "self.recovery_action: str | None = None" in ADAPTER_SOURCE
    assert "action=recovery_action" in ADAPTER_SOURCE
    return_home_block = ADAPTER_SOURCE.split('elif action == "return_home":', 1)[1]
    return_home_block = return_home_block.split('elif action == "patrol_route":', 1)[0]
    assert (
        "_begin_recovery_nav(SAFE_ZONE_FALLBACKS, action=action)" in return_home_block
    )


def test_turtlebot_adapter_has_nav_goal_timeout_guard() -> None:
    assert 'declare_parameter("nav_goal_timeout_s"' in ADAPTER_SOURCE
    assert "def _tick_nav_timeout" in ADAPTER_SOURCE
    assert 'nav2_status="timeout"' in ADAPTER_SOURCE


def test_turtlebot_adapter_publishes_discovery_inventory_topic() -> None:
    assert '"/tfg/perception/detections"' in ADAPTER_SOURCE
    assert "discovery_inventory_for_scenario" in ADAPTER_SOURCE
    assert 'self.scenario_name == "lab_discovery"' in ADAPTER_SOURCE
    assert "rotating_discovery_ground_truth" in ADAPTER_SOURCE
    assert "def _resolve_discovery_object" in ADAPTER_SOURCE
    assert "Referencia ambigua" in ADAPTER_SOURCE
    assert "self.visible_interactable_objects" in ADAPTER_SOURCE


def test_discovery_inventory_is_published_only_after_full_rotation() -> None:
    explore_block = ADAPTER_SOURCE.split('elif action == "explore_environment":', 1)[
        1
    ].split('elif action == "guided_demo_route":', 1)[0]
    assert "pending_discovery_scan = True" in explore_block
    assert "_publish_discovery_inventory()" not in explore_block
    assert "_turn(360.0)" in explore_block
    assert "motion_accumulated_rotation" in ADAPTER_SOURCE
    assert "Reconocimiento 360 completado" in ADAPTER_SOURCE
    assert "Primero debo completar el reconocimiento 360" in ADAPTER_SOURCE


def test_discovery_scan_failures_keep_the_inventory_fail_closed() -> None:
    assert "discovery_inventory_revision" in ADAPTER_SOURCE
    assert 'scan_state="scanning"' in ADAPTER_SOURCE
    assert 'scan_state="failed"' in ADAPTER_SOURCE
    assert 'scan_state="canceled"' in ADAPTER_SOURCE
    assert "available=False" in ADAPTER_SOURCE
    assert "invalidated_discovery_inventory_for_scenario" in ADAPTER_SOURCE
    assert "catalog_allows_interaction" in ADAPTER_SOURCE
