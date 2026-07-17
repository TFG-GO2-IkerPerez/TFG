from __future__ import annotations

import json
import os
from pathlib import Path

from audit_perception_inventory_contract import (
    REPORT_SCHEMA,
    AuditContext,
    audit_inventory,
    generate_lab_discovery_inventory,
    main,
)


def _context(**overrides: object) -> AuditContext:
    base = dict(
        mode="simulation",
        min_detections=4,
        required_classes=("ball", "bottle", "box", "button"),
        require_localized=False,
        require_scan_ready=True,
        inventory_age_s=1.0,
        max_inventory_age_s=30.0,
        perception_healthy=True,
        scan_coverage_complete=True,
        operator_accepted=True,
        source_label="test",
    )
    base.update(overrides)
    return AuditContext(**base)


def test_lab_discovery_generated_inventory_passes_simulation(monkeypatch) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")
    monkeypatch.setenv("TFG_DISCOVERY_MIN_OBJECTS", "8")
    monkeypatch.setenv("TFG_DISCOVERY_MAX_OBJECTS", "8")

    raw = generate_lab_discovery_inventory(
        scenario="lab_discovery", seed=42, min_objects=8, max_objects=8
    )
    report = audit_inventory(raw, _context())

    assert report["schema"] == REPORT_SCHEMA
    assert report["ok"] is True
    assert report["scan_gate"]["ready"] is True
    assert report["inventory"]["detection_count"] >= 8
    classes = report["inventory"]["summary"]["classes"]
    for name in ("ball", "bottle", "box", "button"):
        assert classes[name] >= 1


def test_lab_discovery_generated_inventory_passes_hardware_localized_gate(
    monkeypatch,
) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")
    raw = generate_lab_discovery_inventory(
        scenario="lab_discovery", seed=42, min_objects=8, max_objects=8
    )
    report = audit_inventory(
        raw,
        _context(mode="hardware", require_localized=True, required_classes=("ball",)),
    )

    assert report["ok"] is True
    assert report["scan_gate"]["inputs"]["require_localized"] is True
    assert report["scan_gate"]["inputs"]["localized_count"] > 0
    assert report["scan_gate"]["inputs"]["validated_count"] > 0


def test_generated_inventory_restores_discovery_environment(monkeypatch) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "7")
    monkeypatch.setenv("TFG_DISCOVERY_MIN_OBJECTS", "3")
    monkeypatch.setenv("TFG_DISCOVERY_MAX_OBJECTS", "4")

    inventory = generate_lab_discovery_inventory(
        scenario="lab_discovery", seed=42, min_objects=8, max_objects=8
    )

    assert len(inventory["detections"]) == 8
    assert os.environ["TFG_DISCOVERY_SEED"] == "7"
    assert os.environ["TFG_DISCOVERY_MIN_OBJECTS"] == "3"
    assert os.environ["TFG_DISCOVERY_MAX_OBJECTS"] == "4"


def test_hardware_audit_rejects_2d_only_inventory() -> None:
    raw = {
        "schema": "tfg.perception.inventory.v1",
        "source": "unit-test-2d",
        "detections": [
            {
                "object_id": "ball_orange_1",
                "object_class": "ball",
                "color": "orange",
                "confidence": 0.9,
                "affordances": [
                    "approach",
                    "take_snapshot",
                    "inspect_object",
                    "push_object",
                ],
            }
        ],
    }
    report = audit_inventory(
        raw,
        _context(
            mode="hardware",
            require_localized=True,
            required_classes=("ball",),
            min_detections=1,
        ),
    )

    codes = {issue["code"] for issue in report["issues"]}
    assert report["ok"] is False
    assert "not_validated_for_hardware" in codes
    assert "missing_pose_for_hardware" in codes
    assert "scan_not_ready" in codes


def test_audit_rejects_dangerous_person_contact_affordance() -> None:
    raw = {
        "schema": "tfg.perception.inventory.v1",
        "source": "unit-test-person",
        "detections": [
            {
                "object_id": "person_1",
                "object_class": "person",
                "confidence": 0.95,
                "validated": True,
                "x_m": 1.0,
                "y_m": 0.0,
                "approach_goal": {"x_m": 0.0, "y_m": 0.0, "yaw_deg": 0.0},
                "affordances": ["approach", "push_object"],
            }
        ],
    }
    report = audit_inventory(
        raw,
        _context(required_classes=("person",), min_detections=1),
    )

    codes = {issue["code"] for issue in report["issues"]}
    assert report["ok"] is False
    assert "unexpected_affordance" in codes
    assert "person_contact_affordance" in codes


def test_cli_writes_json_report_for_generated_inventory(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")
    out = tmp_path / "report.json"

    exit_code = main(
        [
            "--generate-lab-discovery",
            "--seed",
            "42",
            "--min-objects",
            "8",
            "--max-objects",
            "8",
            "--output-json",
            str(out),
        ]
    )

    assert exit_code == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["schema"] == REPORT_SCHEMA
    assert payload["ok"] is True
