from __future__ import annotations

import json
from pathlib import Path

from audit_hri_project_phases import MATRIX_PATH, audit_matrix, export_audit


def test_hri_project_phase_audit_validates_current_matrix() -> None:
    matrix = json.loads(MATRIX_PATH.read_text(encoding="utf-8"))

    audit = audit_matrix(matrix)

    assert audit["ready"] is True
    assert audit["hardware_motion_allowed"] is False
    assert audit["policy"]["external_llm_controls_robot"] is False
    assert audit["policy"]["hardware_motion_default"] == "blocked"
    assert audit["readiness_scope"] == "matrix_and_reference_contract_only"
    assert audit["script_execution_claimed"] is False
    assert audit["phase_completion_evidence_complete"] is False
    assert audit["status_summary"]["CLOSED_OFFLINE"] >= 6
    assert audit["status_summary"]["BLOCKED_PHYSICAL"] >= 3
    assert audit["status_summary"]["CLOSED_SIMULATION_ONLY"] == 1
    assert not audit["errors"]


def test_hri_project_phase_audit_checks_references_are_classified() -> None:
    matrix = json.loads(MATRIX_PATH.read_text(encoding="utf-8"))

    audit = audit_matrix(matrix)
    references = []
    for phase in audit["phases"]:
        references.extend(phase["evidence"])
        references.extend(phase["validation"])

    assert references
    assert all(item["valid"] for item in references)
    assert any(item["kind"] == "api_route" for item in references)
    assert any(item["kind"] == "repo_path" for item in references)
    assert any(item["kind"] == "script_command" for item in references)
    assert any(item["kind"] == "future_validation" for item in references)
    assert any(item["kind"] == "physical_review" for item in references)
    script_commands = [item for item in references if item["kind"] == "script_command"]
    assert script_commands
    assert all(item["validation_status"] == "NOT_EXECUTED" for item in script_commands)
    assert all(item["execution_claimed"] is False for item in script_commands)
    assert all("execution is not claimed" in item["detail"] for item in script_commands)
    assert any(
        item["raw"] == "./scripts/validate_hri_offline_release.sh"
        for item in script_commands
    )


def test_hri_project_phase_audit_exports_machine_and_human_reports(
    tmp_path: Path,
) -> None:
    output_dir = tmp_path / "hri_phase_audit"

    paths = export_audit(output_dir, check=True)

    assert paths["json"].exists()
    assert paths["markdown"].exists()
    payload = json.loads(paths["json"].read_text(encoding="utf-8"))
    markdown = paths["markdown"].read_text(encoding="utf-8")

    assert payload["ready"] is True
    assert payload["version"].endswith("v3")
    assert payload["script_execution_claimed"] is False
    assert "Script execution claimed: `False`" in markdown
    assert "## Phase Matrix" in markdown
    assert "| F7_go2_micro_motion_real | BLOCKED_PHYSICAL |" in markdown
