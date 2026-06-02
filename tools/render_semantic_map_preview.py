from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
from xml.etree import ElementTree as ET

REPO_ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = (
    REPO_ROOT / "ros2_ws" / "src" / "mocks" / "mock_hw" / "mock_hw" / "sim_catalog.py"
)
OUTPUT_PATH = REPO_ROOT / "docs" / "assets" / "tfg_semantic_map_definitive.svg"
spec = importlib.util.spec_from_file_location("tfg_sim_catalog_preview", CATALOG_PATH)
if spec is None or spec.loader is None:
    raise RuntimeError(f"No se pudo cargar catalogo semantico: {CATALOG_PATH}")
sim_catalog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sim_catalog)

WIDTH = 1280
HEIGHT = 900
LEFT = 74
TOP = 112
PLOT_WIDTH = 820
PLOT_HEIGHT = 706
LEGEND_X = 940
BOUNDS = sim_catalog.GEOFENCE_BOUNDS
MIN_X = float(BOUNDS["min_x"])
MAX_X = float(BOUNDS["max_x"])
MIN_Y = float(BOUNDS["min_y"])
MAX_Y = float(BOUNDS["max_y"])
SCALE = min(PLOT_WIDTH / (MAX_X - MIN_X), PLOT_HEIGHT / (MAX_Y - MIN_Y))


def sx(x_m: float) -> float:
    return LEFT + (x_m - MIN_X) * SCALE


def sy(y_m: float) -> float:
    return TOP + (MAX_Y - y_m) * SCALE


def add_text(
    root: ET.Element,
    x: float,
    y: float,
    text: str,
    *,
    css_class: str,
    anchor: str = "start",
) -> None:
    node = ET.SubElement(
        root,
        "text",
        {
            "x": f"{x:.1f}",
            "y": f"{y:.1f}",
            "class": css_class,
            "text-anchor": anchor,
        },
    )
    node.text = text


def draw_interactable(root: ET.Element, item: dict[str, object]) -> None:
    x = sx(float(item["x_m"]))
    y = sy(float(item["y_m"]))
    object_class = str(item["object_class"])
    if object_class == "bottle":
        ET.SubElement(
            root,
            "rect",
            {
                "x": f"{x - 8:.1f}",
                "y": f"{y - 18:.1f}",
                "width": "16",
                "height": "25",
                "rx": "5",
                "class": "bottle",
            },
        )
        ET.SubElement(
            root,
            "rect",
            {
                "x": f"{x - 4:.1f}",
                "y": f"{y - 26:.1f}",
                "width": "8",
                "height": "10",
                "rx": "2",
                "class": "bottle",
            },
        )
    elif object_class == "ball":
        ET.SubElement(
            root,
            "circle",
            {"cx": f"{x:.1f}", "cy": f"{y:.1f}", "r": "15", "class": "ball"},
        )
    elif object_class == "box":
        ET.SubElement(
            root,
            "rect",
            {
                "x": f"{x - 17:.1f}",
                "y": f"{y - 14:.1f}",
                "width": "34",
                "height": "28",
                "rx": "3",
                "class": "box",
            },
        )
    elif object_class == "button":
        ET.SubElement(
            root,
            "rect",
            {
                "x": f"{x - 18:.1f}",
                "y": f"{y - 18:.1f}",
                "width": "36",
                "height": "36",
                "rx": "4",
                "class": "button-panel",
            },
        )
        ET.SubElement(
            root,
            "circle",
            {"cx": f"{x:.1f}", "cy": f"{y:.1f}", "r": "10", "class": "button"},
        )

    dx = float(item.get("label_dx", 0.2)) * SCALE
    dy = -float(item.get("label_dy", 0.2)) * SCALE
    add_text(
        root,
        x + dx,
        y + dy,
        str(item["short_label"]).replace("\n", " "),
        css_class="object-label",
    )


def build_svg(*, scenario: str = "lab_semantic") -> ET.ElementTree:
    definition, stations, interactables, obstacles = (
        sim_catalog.scenario_visual_catalog(scenario)
    )
    root = ET.Element(
        "svg",
        {
            "xmlns": "http://www.w3.org/2000/svg",
            "viewBox": f"0 0 {WIDTH} {HEIGHT}",
            "role": "img",
            "aria-label": "Mapa semantico definitivo TFG para Gazebo y RViz",
        },
    )
    style = ET.SubElement(root, "style")
    style.text = """
      .bg { fill: #f6f8fb; }
      .plot { fill: #ffffff; stroke: #d4dce7; stroke-width: 2; }
      .grid { stroke: #edf1f6; stroke-width: 1; }
      .geofence { fill: none; stroke: #e44c3a; stroke-width: 5; }
      .obstacle { fill: #5d6775; stroke: #374151; stroke-width: 1.5; }
      .station { stroke: #ffffff; stroke-width: 3; }
      .station-label, .object-label { fill: #263445; font: 600 14px sans-serif; }
      .title { fill: #1d2b3a; font: 700 30px sans-serif; }
      .subtitle { fill: #506174; font: 400 15px sans-serif; }
      .legend-title { fill: #1d2b3a; font: 700 18px sans-serif; }
      .legend { fill: #405266; font: 400 14px sans-serif; }
      .safe { fill: #2d7ff9; } .charging { fill: #18a957; }
      .inspection { fill: #09a8bf; } .hazard { fill: #dc3d32; }
      .pickup { fill: #eab308; } .visual_target { fill: #facc15; }
      .known_checkpoint { fill: #5f7eea; } .obstacle_course { fill: #8b5cf6; }
      .bottle { fill: #159447; stroke: #0f6d36; stroke-width: 2; }
      .ball { fill: #f97316; stroke: #c2410c; stroke-width: 2; }
      .box { fill: #2384e8; stroke: #155eaa; stroke-width: 2; }
      .button-panel { fill: #667085; stroke: #344054; stroke-width: 2; }
      .button { fill: #ef3340; stroke: #b4232f; stroke-width: 2; }
    """
    ET.SubElement(
        root, "rect", {"width": str(WIDTH), "height": str(HEIGHT), "class": "bg"}
    )
    add_text(
        root,
        LEFT,
        52,
        f"TFG - Mapa semantico de simulacion | {scenario}",
        css_class="title",
    )
    add_text(
        root,
        LEFT,
        80,
        str(definition["description"]),
        css_class="subtitle",
    )
    ET.SubElement(
        root,
        "rect",
        {
            "x": str(LEFT),
            "y": str(TOP),
            "width": f"{PLOT_WIDTH:.1f}",
            "height": f"{PLOT_HEIGHT:.1f}",
            "rx": "8",
            "class": "plot",
        },
    )
    for x_m in range(-3, 4):
        x = sx(float(x_m))
        ET.SubElement(
            root,
            "line",
            {
                "x1": f"{x:.1f}",
                "y1": str(TOP),
                "x2": f"{x:.1f}",
                "y2": f"{TOP + PLOT_HEIGHT:.1f}",
                "class": "grid",
            },
        )
    for y_m in range(-3, 4):
        y = sy(float(y_m))
        ET.SubElement(
            root,
            "line",
            {
                "x1": str(LEFT),
                "y1": f"{y:.1f}",
                "x2": f"{LEFT + PLOT_WIDTH:.1f}",
                "y2": f"{y:.1f}",
                "class": "grid",
            },
        )
    ET.SubElement(
        root,
        "rect",
        {
            "x": f"{sx(MIN_X):.1f}",
            "y": f"{sy(MAX_Y):.1f}",
            "width": f"{(MAX_X - MIN_X) * SCALE:.1f}",
            "height": f"{(MAX_Y - MIN_Y) * SCALE:.1f}",
            "rx": "6",
            "class": "geofence",
        },
    )
    for obstacle in obstacles:
        x = sx(float(obstacle["x_m"]))
        y = sy(float(obstacle["y_m"]))
        width = float(obstacle["sx"]) * SCALE
        height = float(obstacle["sy"]) * SCALE
        ET.SubElement(
            root,
            "rect",
            {
                "x": f"{x - width / 2:.1f}",
                "y": f"{y - height / 2:.1f}",
                "width": f"{width:.1f}",
                "height": f"{height:.1f}",
                "rx": "2",
                "class": "obstacle",
            },
        )
    for station in stations.values():
        x = sx(float(station["x_m"]))
        y = sy(float(station["y_m"]))
        zone_type = str(station["zone_type"])
        ET.SubElement(
            root,
            "circle",
            {
                "cx": f"{x:.1f}",
                "cy": f"{y:.1f}",
                "r": "15",
                "class": f"station {zone_type}",
            },
        )
        dx = float(station.get("label_dx", 0.2)) * SCALE
        dy = -float(station.get("label_dy", 0.2)) * SCALE
        add_text(
            root,
            x + dx,
            y + dy,
            str(station["short_label"]).replace("\n", " "),
            css_class="station-label",
        )
    for item in interactables.values():
        draw_interactable(root, item)

    add_text(root, LEGEND_X, 148, "Lectura operativa", css_class="legend-title")
    legend_lines = (
        "Borde rojo: geofence fisico y logico",
        "Gris: obstaculos con colision",
        "Azul: SAFE / inicio",
        "Verde: carga",
        "Cian: inspeccion",
        "Rojo: riesgo",
        "Amarillo: recogida u objetivo visual",
        "Morado: circuito de obstaculos",
    )
    for index, line in enumerate(legend_lines):
        add_text(root, LEGEND_X, 184 + index * 27, line, css_class="legend")

    add_text(root, LEGEND_X, 442, "Objetos conversacionales", css_class="legend-title")
    object_labels = {
        "bottle_green": "BOT Botella verde: fragil, no empujar",
        "ball_orange": "BALL Pelota naranja: empuje suave",
        "box_blue": "BOX Caja azul: inspeccion sin contacto",
        "button_red": "BTN Boton rojo: futuro brazo D1",
    }
    objects = tuple(object_labels[key] for key in interactables)
    for index, line in enumerate(objects):
        add_text(root, LEGEND_X, 478 + index * 29, line, css_class="legend")

    add_text(root, LEGEND_X, 642, "Politica 3D", css_class="legend-title")
    policy = (
        "Primitivas SDF locales y deterministas.",
        "Sin Blender, Fuel ni descargas en runtime.",
        "Sustituibles por escaneos reales mas tarde.",
    )
    for index, line in enumerate(policy):
        add_text(root, LEGEND_X, 678 + index * 27, line, css_class="legend")
    return ET.ElementTree(root)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--scenario",
        choices=sorted(sim_catalog.SCENARIOS),
        default="lab_semantic",
        help="Escenario visible del preview. Default: lab_semantic",
    )
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    args = parser.parse_args()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    tree = build_svg(scenario=args.scenario)
    ET.indent(tree, space="  ")
    args.output.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        + ET.tostring(tree.getroot(), encoding="unicode")
        + "\n",
        encoding="utf-8",
    )
    print(f"[PASS] Vista semantica generada: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
