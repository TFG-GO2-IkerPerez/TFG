from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import sys
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

REPO_ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = (
    REPO_ROOT / "ros2_ws" / "src" / "mocks" / "mock_hw" / "mock_hw" / "sim_catalog.py"
)
DISCOVERY_PATH = (
    REPO_ROOT
    / "ros2_ws"
    / "src"
    / "mocks"
    / "mock_hw"
    / "mock_hw"
    / "environment_discovery.py"
)
DEFAULT_OUTPUT_ROOT = (
    REPO_ROOT / "var" / "control_center" / "evidence" / "lab_discovery_map"
)
REPORT_VERSION = "2026.06.lab-discovery-map-preview-v1"
WIDTH = 1280
HEIGHT = 900
LEFT = 64
TOP = 96
PLOT_WIDTH = 850
PLOT_HEIGHT = 720
LEGEND_X = 950
INITIAL_CLEARANCE_M = 0.95
APPROACH_STANDOFF_M = 0.75

CLASS_COLORS = {
    "ball": "#f97316",
    "bottle": "#22c55e",
    "box": "#38bdf8",
    "button": "#ef4444",
    "cone": "#fb923c",
    "backpack": "#2563eb",
    "chair": "#9ca3af",
    "cup": "#f43f5e",
    "person": "#a78bfa",
    "unknown": "#e5e7eb",
}


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load module {name}: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@contextmanager
def _temporary_env(values: dict[str, str | None]):
    previous = {key: os.environ.get(key) for key in values}
    try:
        for key, value in values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _timestamp() -> str:
    return datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")


def default_output_dir() -> Path:
    return DEFAULT_OUTPUT_ROOT / _timestamp()


def _rgb_tuple_to_hex(value: Any, fallback: str) -> str:
    if not isinstance(value, (list, tuple)) or len(value) < 3:
        return fallback
    try:
        red, green, blue = (
            max(0, min(255, round(float(component) * 255))) for component in value[:3]
        )
    except (TypeError, ValueError):
        return fallback
    return f"#{red:02x}{green:02x}{blue:02x}"


def build_preview_model(
    *,
    scenario: str = "lab_discovery",
    seed: int | None = None,
    min_objects: int | None = None,
    max_objects: int | None = None,
    initial_pose: tuple[float, float] | None = None,
) -> dict[str, Any]:
    env = {
        "TFG_DISCOVERY_SEED": None if seed is None else str(seed),
        "TFG_DISCOVERY_MIN_OBJECTS": None if min_objects is None else str(min_objects),
        "TFG_DISCOVERY_MAX_OBJECTS": None if max_objects is None else str(max_objects),
    }
    with _temporary_env(env):
        catalog = _load_module("tfg_sim_catalog_preview_runtime", CATALOG_PATH)
        discovery = _load_module(
            "tfg_environment_discovery_preview_runtime", DISCOVERY_PATH
        )
        if initial_pose is None:
            origin = dict(catalog.DISCOVERY_INITIAL_POSE)
            initial_pose = (float(origin["x_m"]), float(origin["y_m"]))
        definition, stations, interactables, obstacles = (
            catalog.scenario_visual_catalog(scenario)
        )
        detections = discovery.build_detection_inventory(
            interactables,
            robot_x_m=initial_pose[0],
            robot_y_m=initial_pose[1],
            robot_yaw_deg=0.0,
            max_range_m=20.0,
        )

    objects: list[dict[str, Any]] = []
    for detection in detections:
        raw = interactables.get(detection.object_id, {})
        approach = detection.approach_goal
        standoff = None
        if approach is not None:
            standoff = math.hypot(
                float(detection.x_m) - float(approach["x_m"]),
                float(detection.y_m) - float(approach["y_m"]),
            )
        distance_from_start = math.hypot(
            float(detection.x_m) - initial_pose[0],
            float(detection.y_m) - initial_pose[1],
        )
        object_class = str(detection.object_class)
        objects.append(
            {
                "object_id": detection.object_id,
                "label": detection.label,
                "object_class": object_class,
                "color_name": detection.color,
                "color": _rgb_tuple_to_hex(
                    raw.get("color"),
                    CLASS_COLORS.get(object_class, CLASS_COLORS["unknown"]),
                ),
                "x_m": float(detection.x_m),
                "y_m": float(detection.y_m),
                "distance_m": float(detection.distance_m),
                "bearing_deg": float(detection.bearing_deg),
                "confidence": float(detection.confidence),
                "approach_goal": approach,
                "approach_standoff_m": None if standoff is None else round(standoff, 3),
                "distance_from_initial_m": round(distance_from_start, 3),
                "risk": detection.risk,
                "affordances": list(detection.affordances),
                "ambiguous": bool(detection.ambiguous),
                "slot_id": str(raw.get("discovery", {}).get("slot_id", "")),
            }
        )

    return {
        "report_version": REPORT_VERSION,
        "scenario": scenario,
        "seed": seed if seed is not None else catalog.discovery_seed_from_env(),
        "initial_pose": {
            "x_m": initial_pose[0],
            "y_m": initial_pose[1],
            "yaw_deg": 0.0,
        },
        "scenario_definition": definition,
        "geofence_bounds": dict(catalog.GEOFENCE_BOUNDS),
        "stations": stations,
        "obstacles": obstacles,
        "objects": objects,
    }


def validate_preview_model(model: dict[str, Any]) -> dict[str, Any]:
    objects = list(model.get("objects", []))
    too_close = [
        item
        for item in objects
        if float(item.get("distance_from_initial_m", 0.0)) < INITIAL_CLEARANCE_M
    ]
    low_standoff = [
        item
        for item in objects
        if item.get("approach_goal") is not None
        and float(item.get("approach_standoff_m") or 0.0) < APPROACH_STANDOFF_M
        and item.get("object_class") != "person"
    ]
    duplicate_groups: dict[str, list[str]] = {}
    for item in objects:
        key = f"{item.get('object_class')}:{item.get('color_name')}"
        duplicate_groups.setdefault(key, []).append(str(item.get("object_id")))
    ambiguous_groups = {
        key: ids for key, ids in duplicate_groups.items() if len(ids) > 1
    }
    status = "FAIL" if too_close or low_standoff else "PASS"
    return {
        "status": status,
        "checks": {
            "initial_clearance": {
                "status": "FAIL" if too_close else "PASS",
                "threshold_m": INITIAL_CLEARANCE_M,
                "violations": [str(item["object_id"]) for item in too_close],
            },
            "approach_standoff": {
                "status": "FAIL" if low_standoff else "PASS",
                "threshold_m": APPROACH_STANDOFF_M,
                "violations": [str(item["object_id"]) for item in low_standoff],
            },
            "ambiguity_expected": {
                "status": "PASS",
                "groups": ambiguous_groups,
                "explanation": "Duplicate class/color groups are allowed; HRI must ask for ordinal clarification.",
            },
        },
        "object_count": len(objects),
        "classes": sorted({str(item.get("object_class")) for item in objects}),
    }


class Projection:
    def __init__(self, bounds: dict[str, Any]) -> None:
        self.min_x = float(bounds["min_x"])
        self.max_x = float(bounds["max_x"])
        self.min_y = float(bounds["min_y"])
        self.max_y = float(bounds["max_y"])
        self.scale = min(
            PLOT_WIDTH / (self.max_x - self.min_x),
            PLOT_HEIGHT / (self.max_y - self.min_y),
        )

    def sx(self, x_m: float) -> float:
        return LEFT + (x_m - self.min_x) * self.scale

    def sy(self, y_m: float) -> float:
        return TOP + (self.max_y - y_m) * self.scale

    def meters(self, value: float) -> float:
        return value * self.scale


def _add_text(
    root: ET.Element,
    x: float,
    y: float,
    text: str,
    css_class: str,
    *,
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


def _draw_grid(root: ET.Element, projection: Projection) -> None:
    for x_m in range(math.floor(projection.min_x), math.ceil(projection.max_x) + 1):
        x = projection.sx(float(x_m))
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
    for y_m in range(math.floor(projection.min_y), math.ceil(projection.max_y) + 1):
        y = projection.sy(float(y_m))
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


def _draw_object(
    root: ET.Element, projection: Projection, item: dict[str, Any]
) -> None:
    x = projection.sx(float(item["x_m"]))
    y = projection.sy(float(item["y_m"]))
    fill = str(
        item.get("color")
        or CLASS_COLORS.get(str(item.get("object_class")), CLASS_COLORS["unknown"])
    )
    object_class = str(item.get("object_class", "unknown"))
    attrs = {"fill": fill, "stroke": "#0f172a", "stroke-width": "2"}
    if object_class == "ball":
        ET.SubElement(
            root,
            "circle",
            {"cx": f"{x:.1f}", "cy": f"{y:.1f}", "r": "17", **attrs},
        )
    elif object_class in {"bottle", "cup"}:
        ET.SubElement(
            root,
            "rect",
            {
                "x": f"{x - 10:.1f}",
                "y": f"{y - 22:.1f}",
                "width": "20",
                "height": "36",
                "rx": "6",
                **attrs,
            },
        )
    elif object_class == "box":
        ET.SubElement(
            root,
            "rect",
            {
                "x": f"{x - 19:.1f}",
                "y": f"{y - 17:.1f}",
                "width": "38",
                "height": "34",
                "rx": "4",
                **attrs,
            },
        )
    elif object_class == "button":
        ET.SubElement(
            root,
            "rect",
            {
                "x": f"{x - 22:.1f}",
                "y": f"{y - 22:.1f}",
                "width": "44",
                "height": "44",
                "rx": "6",
                "fill": "#334155",
                "stroke": "#0f172a",
                "stroke-width": "2",
            },
        )
        ET.SubElement(
            root,
            "circle",
            {"cx": f"{x:.1f}", "cy": f"{y:.1f}", "r": "12", **attrs},
        )
    elif object_class == "cone":
        ET.SubElement(
            root,
            "polygon",
            {
                "points": (
                    f"{x:.1f},{y - 24:.1f} "
                    f"{x - 22:.1f},{y + 18:.1f} "
                    f"{x + 22:.1f},{y + 18:.1f}"
                ),
                **attrs,
            },
        )
    elif object_class == "person":
        ET.SubElement(
            root,
            "circle",
            {"cx": f"{x:.1f}", "cy": f"{y - 17:.1f}", "r": "10", **attrs},
        )
        ET.SubElement(
            root,
            "rect",
            {
                "x": f"{x - 12:.1f}",
                "y": f"{y - 5:.1f}",
                "width": "24",
                "height": "35",
                "rx": "8",
                **attrs,
            },
        )
    elif object_class == "chair":
        ET.SubElement(
            root,
            "rect",
            {
                "x": f"{x - 20:.1f}",
                "y": f"{y - 8:.1f}",
                "width": "40",
                "height": "24",
                "rx": "3",
                **attrs,
            },
        )
        ET.SubElement(
            root,
            "rect",
            {
                "x": f"{x - 20:.1f}",
                "y": f"{y - 34:.1f}",
                "width": "40",
                "height": "15",
                "rx": "3",
                **attrs,
            },
        )
    else:
        ET.SubElement(
            root,
            "rect",
            {
                "x": f"{x - 17:.1f}",
                "y": f"{y - 17:.1f}",
                "width": "34",
                "height": "34",
                "rx": "6",
                **attrs,
            },
        )

    label = f"{item.get('object_class')} {item.get('color_name')}"
    slot = str(item.get("slot_id") or "")
    detail = (
        f"{slot} | {item.get('distance_m')}m" if slot else f"{item.get('distance_m')}m"
    )
    _add_text(root, x + 24, y - 8, label, "object-label")
    _add_text(root, x + 24, y + 12, detail, "object-detail")

    approach = item.get("approach_goal")
    if isinstance(approach, dict):
        ax = projection.sx(float(approach["x_m"]))
        ay = projection.sy(float(approach["y_m"]))
        ET.SubElement(
            root,
            "line",
            {
                "x1": f"{x:.1f}",
                "y1": f"{y:.1f}",
                "x2": f"{ax:.1f}",
                "y2": f"{ay:.1f}",
                "class": "approach-line",
            },
        )
        ET.SubElement(
            root,
            "rect",
            {
                "x": f"{ax - 6:.1f}",
                "y": f"{ay - 6:.1f}",
                "width": "12",
                "height": "12",
                "class": "approach-goal",
            },
        )


def build_svg(model: dict[str, Any], validation: dict[str, Any]) -> ET.ElementTree:
    projection = Projection(dict(model["geofence_bounds"]))
    root = ET.Element(
        "svg",
        {
            "xmlns": "http://www.w3.org/2000/svg",
            "viewBox": f"0 0 {WIDTH} {HEIGHT}",
            "role": "img",
            "aria-label": "Lab discovery map preview",
        },
    )
    style = ET.SubElement(root, "style")
    style.text = """
      .bg { fill: #0b1117; }
      .panel { fill: #111a22; stroke: #263746; stroke-width: 1.5; }
      .grid { stroke: #20303d; stroke-width: 1; }
      .geofence { fill: none; stroke: #f97316; stroke-width: 4; }
      .scan-radius { fill: none; stroke: #38bdf8; stroke-width: 2; stroke-dasharray: 8 8; opacity: 0.85; }
      .start-clearance { fill: none; stroke: #ef4444; stroke-width: 2; stroke-dasharray: 6 7; }
      .approach-line { stroke: #fde68a; stroke-width: 2; stroke-dasharray: 5 5; }
      .approach-goal { fill: #facc15; stroke: #111827; stroke-width: 1.5; }
      .start { fill: #22c55e; stroke: #052e16; stroke-width: 3; }
      .title { fill: #f8fafc; font: 700 28px sans-serif; }
      .subtitle { fill: #b6c2cf; font: 400 15px sans-serif; }
      .object-label { fill: #f8fafc; font: 700 13px sans-serif; }
      .object-detail, .legend { fill: #b6c2cf; font: 400 12px sans-serif; }
      .legend-title { fill: #f8fafc; font: 700 18px sans-serif; }
      .pass { fill: #22c55e; font: 700 15px sans-serif; }
      .fail { fill: #ef4444; font: 700 15px sans-serif; }
    """
    ET.SubElement(
        root, "rect", {"width": str(WIDTH), "height": str(HEIGHT), "class": "bg"}
    )
    _add_text(
        root,
        LEFT,
        42,
        "TFG lab_discovery - preview offline del entorno aleatorio",
        "title",
    )
    _add_text(
        root,
        LEFT,
        70,
        f"seed={model.get('seed')} | objetos={validation.get('object_count')} | estado={validation.get('status')}",
        "subtitle",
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
            "class": "panel",
        },
    )
    _draw_grid(root, projection)
    ET.SubElement(
        root,
        "rect",
        {
            "x": f"{projection.sx(projection.min_x):.1f}",
            "y": f"{projection.sy(projection.max_y):.1f}",
            "width": f"{(projection.max_x - projection.min_x) * projection.scale:.1f}",
            "height": f"{(projection.max_y - projection.min_y) * projection.scale:.1f}",
            "rx": "6",
            "class": "geofence",
        },
    )

    initial = dict(model["initial_pose"])
    sx = projection.sx(float(initial["x_m"]))
    sy = projection.sy(float(initial["y_m"]))
    ET.SubElement(
        root,
        "circle",
        {
            "cx": f"{sx:.1f}",
            "cy": f"{sy:.1f}",
            "r": f"{projection.meters(3.4):.1f}",
            "class": "scan-radius",
        },
    )
    ET.SubElement(
        root,
        "circle",
        {
            "cx": f"{sx:.1f}",
            "cy": f"{sy:.1f}",
            "r": f"{projection.meters(INITIAL_CLEARANCE_M):.1f}",
            "class": "start-clearance",
        },
    )
    ET.SubElement(
        root,
        "circle",
        {"cx": f"{sx:.1f}", "cy": f"{sy:.1f}", "r": "14", "class": "start"},
    )
    _add_text(root, sx + 18, sy - 10, "inicio / observacion orbital", "object-label")
    _add_text(
        root, sx + 18, sy + 10, "radio rojo: zona prohibida inicial", "object-detail"
    )

    for item in model["objects"]:
        _draw_object(root, projection, item)

    _add_text(root, LEGEND_X, 128, "Lectura rapida", "legend-title")
    status_class = "pass" if validation.get("status") == "PASS" else "fail"
    _add_text(
        root, LEGEND_X, 158, f"Validacion: {validation.get('status')}", status_class
    )
    _add_text(root, LEGEND_X, 188, "Linea amarilla: objetivo de aproximacion", "legend")
    _add_text(
        root, LEGEND_X, 210, "Circulo azul: cobertura perceptiva simulada", "legend"
    )
    _add_text(root, LEGEND_X, 232, "Persona: solo aproximacion social", "legend")
    _add_text(
        root, LEGEND_X, 254, "Duplicados: se resuelven por dialogo ordinal", "legend"
    )
    y = 296
    for item in model["objects"][:14]:
        text = f"{item['object_id']}: {item['object_class']} {item['color_name']}"
        _add_text(root, LEGEND_X, y, text, "legend")
        y += 22
    return ET.ElementTree(root)


def write_preview(model: dict[str, Any], output_dir: Path) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    validation = validate_preview_model(model)
    svg_path = output_dir / "map_preview.svg"
    summary_path = output_dir / "map_preview.json"
    tree = build_svg(model, validation)
    ET.indent(tree, space="  ")
    tree.write(svg_path, encoding="utf-8", xml_declaration=True)
    payload = {
        **model,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "validation": validation,
        "paths": {
            "svg": str(svg_path.resolve(strict=False)),
            "summary": str(summary_path.resolve(strict=False)),
        },
    }
    summary_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return {"svg": svg_path, "summary": summary_path}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Renderiza un preview SVG offline del escenario lab_discovery."
    )
    parser.add_argument("--scenario", default="lab_discovery")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--min-objects", type=int, default=None)
    parser.add_argument("--max-objects", type=int, default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args(argv)

    try:
        model = build_preview_model(
            scenario=args.scenario,
            seed=args.seed,
            min_objects=args.min_objects,
            max_objects=args.max_objects,
        )
        paths = write_preview(model, args.output_dir or default_output_dir())
        validation = validate_preview_model(model)
    except Exception as exc:  # pragma: no cover - CLI guard
        print(
            f"[FAIL] No se pudo renderizar preview lab_discovery: {exc}",
            file=sys.stderr,
        )
        return 1

    print(f"[PASS] Preview lab_discovery: {paths['svg']}")
    print(f"[INFO] Summary: {paths['summary']}")
    print(
        f"[INFO] Validation: {validation['status']} "
        f"objects={validation['object_count']}"
    )
    return 0 if validation["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
