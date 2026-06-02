from __future__ import annotations

import json
from pathlib import Path

from export_hri_contract_audit import export_audit


def test_export_hri_contract_audit_writes_machine_and_human_reports(
    tmp_path: Path,
) -> None:
    output_dir = tmp_path / "hri_contract_audit"

    paths = export_audit(output_dir, check=True)

    assert paths["latest_json"].exists()
    assert paths["latest_markdown"].exists()
    payload = json.loads(paths["latest_json"].read_text(encoding="utf-8"))
    audit = payload["hri_contract_audit"]
    contract = payload["action_contract"]
    markdown = paths["latest_markdown"].read_text(encoding="utf-8")

    assert audit["ready"] is True
    assert audit["external_model"] == "disabled"
    assert audit["total_actions"] >= 23
    assert contract["version"].startswith("2026.")
    assert "## Action Matrix" in markdown
    assert "## Object Affordance Matrix" in markdown
    assert "| move_forward | base | bounded_distance |" in markdown
    assert "| bottle |" in markdown
