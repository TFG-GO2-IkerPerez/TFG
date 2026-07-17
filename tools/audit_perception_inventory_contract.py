"""Audit a perception inventory against the TFG scan-first HRI contract.

Offline utility: it reads a JSON inventory or generates the deterministic
``lab_discovery`` mock inventory, normalizes it exactly as ``voice_gateway`` does,
and checks whether the result is safe enough to unlock object-directed HRI.

It never imports ROS, never starts Gazebo and never loads YOLO weights. The same
report is useful for simulation evidence and for real-robot perception bundles.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_ROOT = REPO_ROOT / "tools"
PACKAGE_ROOTS = (
    REPO_ROOT / "ros2_ws" / "src" / "bridges" / "perception_bridge",
    REPO_ROOT / "ros2_ws" / "src" / "apps" / "voice_gateway",
    REPO_ROOT / "ros2_ws" / "src" / "mocks" / "mock_hw",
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

REPORT_SCHEMA = "tfg.perception.inventory-audit.v1"
INVENTORY_SCHEMA = "tfg.perception.inventory.v1"
DEFAULT_REQUIRED_CLASSES = ("ball", "bottle", "box", "button")
CONTACT_AFFORDANCES = {"push_object", "grasp_object", "press_button"}


for path in (*PACKAGE_ROOTS, TOOLS_ROOT):
    resolved = str(path.resolve())
    if resolved not in sys.path:
        sys.path.insert(0, resolved)

from perception_bridge.contracts import affordances_for_class  # noqa: E402
from perception_bridge.scan_gate import (  # noqa: E402
    gate_action,
    is_scan_ready,
    scan_inputs_from_inventory,
)
from voice_gateway.perception_events import normalize_inventory  # noqa: E402


@dataclass
class AuditIssue:
    severity: str
    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"severity": self.severity, "code": self.code, "message": self.message}


@dataclass
class AuditContext:
    mode: str
    min_detections: int
    required_classes: tuple[str, ...]
    require_localized: bool
    require_scan_ready: bool
    inventory_age_s: float | None
    max_inventory_age_s: float
    perception_healthy: bool
    scan_coverage_complete: bool
    operator_accepted: bool
    source_label: str
    issues: list[AuditIssue] = field(default_factory=list)

    def fail(self, code: str, message: str) -> None:
        self.issues.append(AuditIssue("error", code, message))

    def warn(self, code: str, message: str) -> None:
        self.issues.append(AuditIssue("warning", code, message))

    @property
    def ok(self) -> bool:
        return not any(issue.severity == "error" for issue in self.issues)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _load_discovery_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "tfg_environment_discovery", DISCOVERY_PATH
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"No se pudo cargar discovery module: {DISCOVERY_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def generate_lab_discovery_inventory(
    *,
    scenario: str,
    seed: int | None,
    min_objects: int | None,
    max_objects: int | None,
) -> dict[str, Any]:
    overrides = {
        "TFG_DISCOVERY_SEED": seed,
        "TFG_DISCOVERY_MIN_OBJECTS": min_objects,
        "TFG_DISCOVERY_MAX_OBJECTS": max_objects,
    }
    previous = {name: os.environ.get(name) for name in overrides}
    try:
        for name, value in overrides.items():
            if value is not None:
                os.environ[name] = str(value)
        module = _load_discovery_module()
        return dict(module.discovery_inventory_for_scenario(scenario))
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def load_inventory(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"No se pudo leer inventario JSON {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("El inventario debe tener raiz JSON objeto.")
    return payload


def _as_detection_list(inventory: dict[str, Any]) -> list[dict[str, Any]]:
    detections = inventory.get("detections")
    if not isinstance(detections, list):
        return []
    return [item for item in detections if isinstance(item, dict)]


def _class_set(detections: list[dict[str, Any]]) -> set[str]:
    return {
        str(item.get("object_class") or "")
        for item in detections
        if item.get("object_class")
    }


def _has_pose(item: dict[str, Any]) -> bool:
    goal = item.get("approach_goal")
    return all(key in item for key in ("x_m", "y_m")) or (
        isinstance(goal, dict) and "x_m" in goal and "y_m" in goal
    )


def _check_detection(item: dict[str, Any], index: int, ctx: AuditContext) -> None:
    prefix = f"detections[{index}]"
    object_id = item.get("object_id") or item.get("name")
    object_class = str(item.get("object_class") or "")
    if not object_id:
        ctx.fail("missing_object_id", f"{prefix}: falta object_id/name.")
    if not object_class:
        ctx.fail("missing_object_class", f"{prefix}: falta object_class.")
        return
    try:
        confidence = float(item.get("confidence"))
    except (TypeError, ValueError):
        ctx.fail("invalid_confidence", f"{prefix}: confidence debe ser numerico.")
        confidence = -1.0
    if not 0.0 <= confidence <= 1.0:
        ctx.fail("confidence_out_of_range", f"{prefix}: confidence fuera de [0,1].")

    affordances = item.get("affordances")
    if not isinstance(affordances, list) or not all(
        isinstance(v, str) for v in affordances
    ):
        ctx.fail(
            "invalid_affordances", f"{prefix}: affordances debe ser lista de strings."
        )
        affordances = []
    expected = set(affordances_for_class(object_class))
    supplied = set(affordances)
    if not supplied:
        ctx.fail("missing_affordances", f"{prefix}: sin affordances publicadas.")
    elif supplied - expected:
        ctx.fail(
            "unexpected_affordance",
            f"{prefix}: affordances no permitidas para {object_class}: {sorted(supplied - expected)}.",
        )
    elif expected - supplied:
        ctx.warn(
            "partial_affordances",
            f"{prefix}: affordances parciales para {object_class}: faltan {sorted(expected - supplied)}.",
        )

    if object_class == "person" and CONTACT_AFFORDANCES & supplied:
        ctx.fail(
            "person_contact_affordance",
            f"{prefix}: una persona nunca admite contacto fisico.",
        )
    if object_class == "bottle" and "push_object" in supplied:
        ctx.fail(
            "bottle_push_forbidden", f"{prefix}: una botella no debe anunciar empuje."
        )
    if object_class == "ball" and "push_object" not in supplied:
        ctx.warn(
            "ball_without_push", f"{prefix}: pelota sin push_object; baja utilidad HRI."
        )
    if object_class == "button" and "press_button" not in supplied:
        ctx.warn(
            "button_without_press",
            f"{prefix}: boton sin press_button; baja utilidad HRI.",
        )

    if ctx.require_localized:
        if not bool(item.get("validated")):
            ctx.fail(
                "not_validated_for_hardware",
                f"{prefix}: hardware exige validated=true.",
            )
        if not _has_pose(item):
            ctx.fail(
                "missing_pose_for_hardware",
                f"{prefix}: hardware exige pose/approach_goal localizado.",
            )
    elif item.get("validated") is True and not _has_pose(item):
        ctx.warn(
            "validated_without_pose", f"{prefix}: validated=true sin pose navegable."
        )


def audit_inventory(raw_payload: dict[str, Any], ctx: AuditContext) -> dict[str, Any]:
    inventory = normalize_inventory(raw_payload)
    detections = _as_detection_list(inventory)

    if inventory.get("schema") != INVENTORY_SCHEMA:
        ctx.fail("invalid_schema", f"schema debe ser {INVENTORY_SCHEMA}.")
    if not bool(inventory.get("available")):
        ctx.fail("inventory_unavailable", "El inventario no esta disponible.")
    if int(inventory.get("detection_count") or 0) != len(detections):
        ctx.fail(
            "detection_count_mismatch", "detection_count no coincide con detections."
        )
    if len(detections) < ctx.min_detections:
        ctx.fail(
            "not_enough_detections",
            f"Se esperaban al menos {ctx.min_detections} detecciones y hay {len(detections)}.",
        )

    classes = _class_set(detections)
    missing_classes = [name for name in ctx.required_classes if name not in classes]
    if missing_classes:
        ctx.fail(
            "missing_required_classes", f"Faltan clases requeridas: {missing_classes}."
        )

    for index, item in enumerate(detections):
        _check_detection(item, index, ctx)

    inputs = scan_inputs_from_inventory(
        inventory,
        inventory_age_s=ctx.inventory_age_s,
        max_inventory_age_s=ctx.max_inventory_age_s,
        require_localized=ctx.require_localized,
        perception_healthy=ctx.perception_healthy,
        scan_coverage_complete=ctx.scan_coverage_complete,
        operator_accepted=ctx.operator_accepted,
    )
    gate = gate_action("find_visual_target", inputs)
    scan_ready = is_scan_ready(inputs)
    if ctx.require_scan_ready and not scan_ready:
        ctx.fail("scan_not_ready", gate.reason)

    return {
        "schema": REPORT_SCHEMA,
        "ok": ctx.ok,
        "created_at": utc_now(),
        "source": ctx.source_label,
        "mode": ctx.mode,
        "requirements": {
            "min_detections": ctx.min_detections,
            "required_classes": list(ctx.required_classes),
            "require_localized": ctx.require_localized,
            "require_scan_ready": ctx.require_scan_ready,
            "inventory_age_s": ctx.inventory_age_s,
            "max_inventory_age_s": ctx.max_inventory_age_s,
        },
        "inventory": {
            "schema": inventory.get("schema"),
            "scenario": inventory.get("scenario"),
            "source": inventory.get("source"),
            "mode": inventory.get("mode"),
            "available": inventory.get("available"),
            "detection_count": inventory.get("detection_count"),
            "summary": inventory.get("summary"),
        },
        "scan_gate": {
            "ready": scan_ready,
            "decision": gate.to_dict(),
            "inputs": {
                "detection_count": inputs.detection_count,
                "localized_count": inputs.localized_count,
                "validated_count": inputs.validated_count,
                "require_localized": inputs.require_localized,
                "inventory_age_s": inputs.inventory_age_s,
            },
        },
        "issues": [issue.to_dict() for issue in ctx.issues],
    }


def _parse_required_classes(raw: str) -> tuple[str, ...]:
    if not raw.strip():
        return ()
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--inventory-json", type=Path, help="Inventario JSON existente."
    )
    source.add_argument(
        "--generate-lab-discovery",
        action="store_true",
        help="Genera inventario mock lab_discovery antes de auditar.",
    )
    parser.add_argument("--scenario", default="lab_discovery")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--min-objects", type=int, default=None)
    parser.add_argument("--max-objects", type=int, default=None)
    parser.add_argument(
        "--mode", choices=("simulation", "hardware"), default="simulation"
    )
    parser.add_argument("--min-detections", type=int, default=4)
    parser.add_argument(
        "--require-classes",
        default=",".join(DEFAULT_REQUIRED_CLASSES),
        help="Lista separada por comas. Vacio para no exigir clases concretas.",
    )
    parser.add_argument("--require-localized", action="store_true")
    parser.add_argument("--no-require-scan-ready", action="store_true")
    parser.add_argument("--inventory-age-s", type=float, default=1.0)
    parser.add_argument("--max-inventory-age-s", type=float, default=30.0)
    parser.add_argument("--perception-unhealthy", action="store_true")
    parser.add_argument("--scan-coverage-incomplete", action="store_true")
    parser.add_argument("--operator-not-accepted", action="store_true")
    parser.add_argument("--output-json", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.inventory_json:
            raw = load_inventory(args.inventory_json)
            source_label = str(args.inventory_json)
        else:
            raw = generate_lab_discovery_inventory(
                scenario=args.scenario,
                seed=args.seed,
                min_objects=args.min_objects,
                max_objects=args.max_objects,
            )
            source_label = f"generated:{args.scenario}"
    except Exception as exc:  # pragma: no cover - CLI guard
        print(f"[FAIL] No se pudo cargar inventario: {exc}", file=sys.stderr)
        return 2

    require_localized = bool(args.require_localized or args.mode == "hardware")
    ctx = AuditContext(
        mode=args.mode,
        min_detections=max(0, args.min_detections),
        required_classes=_parse_required_classes(args.require_classes),
        require_localized=require_localized,
        require_scan_ready=not args.no_require_scan_ready,
        inventory_age_s=args.inventory_age_s,
        max_inventory_age_s=args.max_inventory_age_s,
        perception_healthy=not args.perception_unhealthy,
        scan_coverage_complete=not args.scan_coverage_incomplete,
        operator_accepted=not args.operator_not_accepted,
        source_label=source_label,
    )
    report = audit_inventory(raw, ctx)

    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(
            json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    status = "PASS" if report["ok"] else "FAIL"
    print(
        f"[{status}] Perception inventory audit: "
        f"detections={report['inventory']['detection_count']} "
        f"scan_ready={report['scan_gate']['ready']} mode={args.mode}"
    )
    for issue in report["issues"]:
        prefix = "WARN" if issue["severity"] == "warning" else "FAIL"
        print(f"  [{prefix}] {issue['code']}: {issue['message']}")
    if args.output_json:
        print(f"[INFO] Report: {args.output_json}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":  # pragma: no cover - CLI
    raise SystemExit(main())
