from __future__ import annotations

import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = REPO_ROOT / "config/lab/go2_gate_evidence.schema.json"
LAB_DAY_PATH = REPO_ROOT / "scripts/go2_lab_day.sh"


def test_go2_gate_evidence_schema_keeps_activation_effect_none() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["properties"]["version"]["const"] == "2026.05.go2-gate-evidence-v1"
    assert schema["properties"]["activation_effect"]["const"] == "none"
    assert {"gate_id", "status", "operator", "activation_effect"} <= set(
        schema["required"]
    )


def test_go2_lab_day_exposes_supervised_gate_workflow() -> None:
    source = LAB_DAY_PATH.read_text(encoding="utf-8")
    assert "gates-init" in source
    assert "gates-report" in source
    assert "go2_lab_gate_evidence.sh" in source
