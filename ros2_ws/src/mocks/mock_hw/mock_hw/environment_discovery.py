from __future__ import annotations

import math
import importlib.util
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

try:
    from .sim_catalog import DISCOVERY_INITIAL_POSE, scenario_visual_catalog
except ImportError:  # pragma: no cover - CLI/importlib fallback
    catalog_path = Path(__file__).with_name("sim_catalog.py")
    spec = importlib.util.spec_from_file_location("tfg_sim_catalog", catalog_path)
    if spec is None or spec.loader is None:
        raise
    sim_catalog = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sim_catalog)
    scenario_visual_catalog = sim_catalog.scenario_visual_catalog
    DISCOVERY_INITIAL_POSE = sim_catalog.DISCOVERY_INITIAL_POSE


@dataclass(frozen=True)
class SemanticDetection:
    object_id: str
    label: str
    object_class: str
    color: str
    x_m: float
    y_m: float
    distance_m: float
    bearing_deg: float
    confidence: float
    approach_goal: dict[str, float] | None
    risk: str
    affordances: tuple[str, ...]
    ambiguous: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_CLASS_AFFORDANCES: dict[str, tuple[str, ...]] = {
    "ball": ("approach", "take_snapshot", "inspect_object", "push_object"),
    "bottle": ("approach", "take_snapshot", "inspect_object", "grasp_object"),
    "box": ("approach", "take_snapshot", "inspect_object"),
    "button": ("approach", "take_snapshot", "press_button"),
    # Clases extra de lab_discovery. La mochila solo anuncia una manipulacion
    # condicionada: su peso y contenido no se conocen durante el reconocimiento.
    "cone": ("approach", "take_snapshot", "inspect_object"),
    "backpack": (
        "approach",
        "take_snapshot",
        "inspect_object",
        "hold_if_d1_validated",
    ),
    "chair": ("approach", "take_snapshot", "inspect_object"),
    "cup": (
        "approach",
        "take_snapshot",
        "inspect_object",
        "hold_if_d1_validated",
    ),
    "person": (
        "approach",
        "conversation",
        "report_status",
        "ask_for_permission",
        "take_snapshot_with_permission",
    ),
}

_DEFAULT_AFFORDANCES = ("approach", "take_snapshot", "inspect_object")


def normalize_angle_deg(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


def affordances_for_object(object_class: str) -> tuple[str, ...]:
    return _CLASS_AFFORDANCES.get(object_class, _DEFAULT_AFFORDANCES)


def catalog_allows_interaction(action: str, object_spec: dict[str, Any] | None) -> bool:
    """Authorize a mock interaction only from the catalog's class semantics."""

    if not isinstance(object_spec, dict):
        return False
    object_class = str(object_spec.get("object_class") or "unknown")
    return action in affordances_for_object(object_class)


def build_detection_inventory(
    interactables: dict[str, dict[str, Any]],
    *,
    robot_x_m: float | None = None,
    robot_y_m: float | None = None,
    robot_yaw_deg: float | None = None,
    max_range_m: float = 3.4,
) -> list[SemanticDetection]:
    """Build an orbital semantic inventory from simulated ground truth.

    The output mirrors the fixed external camera plus spatial-validation contract:
    class, color, approximate map pose, range, bearing and affordances. It never
    authorizes motion by itself; safety still validates approach goals and object
    actions downstream.
    """

    scan_x = float(DISCOVERY_INITIAL_POSE["x_m"] if robot_x_m is None else robot_x_m)
    scan_y = float(DISCOVERY_INITIAL_POSE["y_m"] if robot_y_m is None else robot_y_m)
    scan_yaw = float(
        DISCOVERY_INITIAL_POSE["yaw_deg"] if robot_yaw_deg is None else robot_yaw_deg
    )

    class_color_counts: dict[tuple[str, str], int] = {}
    for item in interactables.values():
        key = (
            str(item.get("object_class", "unknown")),
            str(item.get("color_name", "")),
        )
        class_color_counts[key] = class_color_counts.get(key, 0) + 1

    detections: list[SemanticDetection] = []
    for object_id, item in interactables.items():
        x_m = float(item["x_m"])
        y_m = float(item["y_m"])
        dx = x_m - scan_x
        dy = y_m - scan_y
        distance = math.hypot(dx, dy)
        if distance > max_range_m:
            continue

        object_class = str(item.get("object_class", "unknown"))
        color = str(item.get("color_name", "unknown"))
        bearing = normalize_angle_deg(math.degrees(math.atan2(dy, dx)) - scan_yaw)
        confidence = max(0.62, min(0.98, 0.98 - distance * 0.06))
        approach_raw = item.get("approach_goal")
        if isinstance(approach_raw, dict):
            approach_goal: dict[str, float] | None = {
                "x_m": float(approach_raw.get("x_m", x_m)),
                "y_m": float(approach_raw.get("y_m", y_m)),
                "yaw_deg": float(approach_raw.get("yaw_deg", 0.0)),
            }
        else:
            approach_goal = None
        detections.append(
            SemanticDetection(
                object_id=object_id,
                label=str(item.get("label", object_id)),
                object_class=object_class,
                color=color,
                x_m=x_m,
                y_m=y_m,
                distance_m=round(distance, 3),
                bearing_deg=round(bearing, 1),
                confidence=round(confidence, 3),
                approach_goal=approach_goal,
                risk=str(item.get("risk", "unknown")),
                affordances=affordances_for_object(object_class),
                ambiguous=class_color_counts.get((object_class, color), 0) > 1,
            )
        )

    detections.sort(key=lambda item: (item.distance_m, item.object_id))
    return detections


def discovery_inventory_for_scenario(
    scenario: str = "lab_discovery",
    *,
    robot_x_m: float | None = None,
    robot_y_m: float | None = None,
    robot_yaw_deg: float | None = None,
    max_range_m: float = 3.4,
    updated_at: str | None = None,
) -> dict[str, Any]:
    definition, _stations, interactables, _obstacles = scenario_visual_catalog(scenario)
    scan_x = float(DISCOVERY_INITIAL_POSE["x_m"] if robot_x_m is None else robot_x_m)
    scan_y = float(DISCOVERY_INITIAL_POSE["y_m"] if robot_y_m is None else robot_y_m)
    scan_yaw = float(
        DISCOVERY_INITIAL_POSE["yaw_deg"] if robot_yaw_deg is None else robot_yaw_deg
    )
    detections = build_detection_inventory(
        interactables,
        robot_x_m=scan_x,
        robot_y_m=scan_y,
        robot_yaw_deg=scan_yaw,
        max_range_m=max_range_m,
    )
    inventory = {
        "scenario": scenario,
        "scan_origin": {"x_m": scan_x, "y_m": scan_y, "yaw_deg": scan_yaw},
        "mode": "semantic_discovery_ground_truth",
        "source": "semantic_discovery_ground_truth",
        "scan_state": "ready",
        "available": True,
        "requires_real_perception_replacement": True,
        "scenario_definition": definition,
        "detections": [item.to_dict() for item in detections],
    }
    if updated_at is not None:
        revision = updated_at.strip()
        if not revision:
            raise ValueError("updated_at must identify a non-empty inventory revision")
        inventory["updated_at"] = revision
    return inventory


def invalidated_discovery_inventory_for_scenario(
    scenario: str = "lab_discovery",
    *,
    updated_at: str,
    scan_state: str,
    reason: str,
) -> dict[str, Any]:
    """Publish a new, explicitly unusable revision while a scan is not valid."""

    revision = updated_at.strip()
    if not revision:
        raise ValueError("updated_at must identify a non-empty inventory revision")
    if scan_state not in {"scanning", "failed", "canceled", "camera_unavailable"}:
        raise ValueError(
            "scan_state must be scanning, failed, canceled, or camera_unavailable"
        )
    invalid_reason = reason.strip()
    if not invalid_reason:
        raise ValueError("reason must explain why the inventory is unavailable")
    definition, _stations, _interactables, _obstacles = scenario_visual_catalog(
        scenario
    )
    return {
        "scenario": scenario,
        "mode": "semantic_discovery_invalidated",
        "source": "semantic_discovery_ground_truth",
        "scan_state": scan_state,
        "available": False,
        "updated_at": revision,
        "invalid_reason": invalid_reason,
        "requires_real_perception_replacement": True,
        "scenario_definition": definition,
        "detections": [],
    }
