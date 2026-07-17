from __future__ import annotations

import json
from pathlib import Path

from render_lab_discovery_map_preview import (
    build_preview_model,
    validate_preview_model,
    write_preview,
)


def test_lab_discovery_map_preview_renders_svg_and_summary(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")
    model = build_preview_model(
        scenario="lab_discovery", seed=42, min_objects=8, max_objects=8
    )

    paths = write_preview(model, tmp_path)

    svg = paths["svg"].read_text(encoding="utf-8")
    summary = json.loads(paths["summary"].read_text(encoding="utf-8"))
    assert "inicio / observacion orbital" in svg
    assert "Circulo azul: cobertura perceptiva simulada" in svg
    assert "Linea amarilla: objetivo de aproximacion" in svg
    assert "discovery_" in svg
    assert summary["validation"]["status"] == "PASS"
    assert summary["validation"]["object_count"] == 8
    assert {item["object_class"] for item in summary["objects"]} >= {
        "ball",
        "bottle",
        "box",
        "button",
        "cup",
        "person",
    }


def test_lab_discovery_map_preview_fails_when_object_starts_too_close() -> None:
    model = {
        "objects": [
            {
                "object_id": "too_close_ball",
                "object_class": "ball",
                "color_name": "orange",
                "distance_from_initial_m": 0.3,
                "approach_goal": {"x_m": 0.0, "y_m": 0.0, "yaw_deg": 0.0},
                "approach_standoff_m": 0.9,
            }
        ]
    }

    validation = validate_preview_model(model)

    assert validation["status"] == "FAIL"
    assert validation["checks"]["initial_clearance"]["violations"] == ["too_close_ball"]


def test_lab_discovery_map_preview_detects_low_object_standoff() -> None:
    model = {
        "objects": [
            {
                "object_id": "unsafe_bottle",
                "object_class": "bottle",
                "color_name": "green",
                "distance_from_initial_m": 2.0,
                "approach_goal": {"x_m": 0.0, "y_m": 0.0, "yaw_deg": 0.0},
                "approach_standoff_m": 0.2,
            }
        ]
    }

    validation = validate_preview_model(model)

    assert validation["status"] == "FAIL"
    assert validation["checks"]["approach_standoff"]["violations"] == ["unsafe_bottle"]
