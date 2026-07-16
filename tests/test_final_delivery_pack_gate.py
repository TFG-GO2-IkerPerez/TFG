from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/audit_final_delivery_pack.sh"

REQUIRED_CONTENT = {
    "docs/entrega/00_Indice_memoria_TFG_HRI.md": (
        "No se delega el control del robot a un LLM\n"
    ),
    "docs/entrega/01_Contribuciones_y_evidencias.md": (
        "physical_motion_allowed=false\n"
    ),
    "docs/entrega/02_Guia_exposicion_tecnica.md": "Limitaciones honestas\n",
    "docs/entrega/03_Diagramas_arquitectura_HRI.md": (
        "LLM opcional\nSafetySupervisor\nphysical_motion_allowed=false\n"
    ),
    "docs/entrega/04_Cierre_simulacion_sin_robot.md": (
        "simulacion sin robot real\n"
        "var/simulation_release/latest.json\n"
        "validate_pre_lab_release_gate.sh\n"
        "DEFERRED_TO_SUPERVISED_LAB\n"
    ),
}
OTHER_REQUIRED = [
    "docs/usuario/25_Reencuadre_formal_TFG_HRI.md",
    "docs/usuario/22_Asistente_proactivo_y_grafo_HRI.md",
    "docs/usuario/32_Evaluacion_usuarios_no_expertos.md",
    "config/hri/project_phase_matrix.json",
    "config/hri/non_expert_user_study_protocol.json",
    "config/lab/go2_real_adapter_contract.json",
    "config/lab/go2_physical_stop_protocol.json",
    "scripts/README.md",
    "scripts/validate_hri_offline_release.sh",
    "scripts/go2_lab_day.sh",
    "scripts/analyze_hri_user_study_results.sh",
    "docs/governance/09_script_catalog_and_layout.md",
]


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _run(*command: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


@pytest.fixture
def delivery_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    scripts = repo / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy2(SCRIPT, scripts / SCRIPT.name)
    _write(repo / ".gitignore", "var/\n")
    for relative, content in REQUIRED_CONTENT.items():
        _write(repo / relative, content)
    for relative in OTHER_REQUIRED:
        _write(repo / relative, "fixture\n")

    phase_script = scripts / "audit_hri_project_phases.sh"
    _write(
        phase_script,
        """#!/usr/bin/env bash
set -euo pipefail
mkdir -p var/reports/hri_phase_audit
cat >var/reports/hri_phase_audit/latest.json <<'JSON'
{"version":"2026.07.hri-project-phase-audit-v3","ready":true,"readiness_scope":"matrix_and_reference_contract_only","script_execution_claimed":false,"phase_completion_evidence_complete":false}
JSON
""",
    )
    for name in (
        "audit_hri_user_study_protocol.sh",
        "audit_repository_structure.sh",
    ):
        _write(scripts / name, "#!/usr/bin/env bash\nexit 0\n")
    for path in scripts.glob("*.sh"):
        path.chmod(0o755)

    assert _run("git", "init", "-q", cwd=repo).returncode == 0
    assert (
        _run(
            "git", "config", "user.email", "tests@example.invalid", cwd=repo
        ).returncode
        == 0
    )
    assert (
        _run("git", "config", "user.name", "Delivery Tests", cwd=repo).returncode == 0
    )
    assert _run("git", "add", ".", cwd=repo).returncode == 0
    assert _run("git", "commit", "-qm", "fixture", cwd=repo).returncode == 0
    return repo


def test_final_delivery_pack_emits_current_non_actuating_evidence(
    delivery_repo: Path,
) -> None:
    output = delivery_repo / "var/final_delivery_pack/latest.json"

    completed = _run(
        "bash",
        str(delivery_repo / "scripts" / SCRIPT.name),
        "--output",
        str(output),
        cwd=delivery_repo,
    )

    assert completed.returncode == 0, completed.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    commit = _run("git", "rev-parse", "HEAD", cwd=delivery_repo).stdout.strip()
    assert report["schema"] == "tfg.final-delivery-pack.v1"
    assert report["status"] == "PASS"
    assert report["complete"] is True
    assert report["git"]["commit"] == commit
    assert report["git"]["tracked_worktree_clean"] is True
    assert report["freshness"]["is_fresh"] is True
    assert report["safety"] == {
        "activation_effect": "none",
        "physical_motion_allowed": False,
        "physical_or_presential_gates_required": True,
        "physical_or_presential_gates_satisfied": False,
        "physical_or_presential_gates_required_for_this_scope": False,
        "physical_or_presential_gates_status": "DEFERRED_TO_SUPERVISED_LAB",
    }
    assert report["git"]["worktree_clean"] is True
    assert report["git"]["untracked_files_checked"] is True


def test_final_delivery_pack_rejects_untracked_source(delivery_repo: Path) -> None:
    _write(delivery_repo / "unexpected_runtime.py", "raise RuntimeError('untracked')\n")
    output = delivery_repo / "var/final_delivery_pack/latest.json"

    completed = _run(
        "bash",
        str(delivery_repo / "scripts" / SCRIPT.name),
        "--output",
        str(output),
        cwd=delivery_repo,
    )

    assert completed.returncode == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    checks = {item["name"]: item for item in report["required_results"]}
    assert checks["git_state_final"]["status"] == "FAIL"
    assert "unexpected_runtime.py" in "\n".join(
        checks["git_state_final"]["worktree_status"]
    )


def test_final_delivery_pack_rejects_timestamped_evidence_as_current(
    delivery_repo: Path,
) -> None:
    closeout = delivery_repo / "docs/entrega/04_Cierre_simulacion_sin_robot.md"
    closeout.write_text(
        closeout.read_text(encoding="utf-8")
        + "PASS: /tmp/var/hri_offline_release/20260101-120000\n",
        encoding="utf-8",
    )
    assert _run("git", "add", str(closeout), cwd=delivery_repo).returncode == 0
    assert (
        _run("git", "commit", "-qm", "add stale evidence", cwd=delivery_repo).returncode
        == 0
    )
    output = delivery_repo / "var/final_delivery_pack/latest.json"

    completed = _run(
        "bash",
        str(delivery_repo / "scripts" / SCRIPT.name),
        "--output",
        str(output),
        cwd=delivery_repo,
    )

    assert completed.returncode == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["status"] == "FAIL"
    checks = {item["name"]: item for item in report["required_results"]}
    assert checks["document_contracts"]["status"] == "FAIL"
    assert "timestamped var evidence" in checks["document_contracts"]["errors"][0]


def test_final_delivery_pack_source_has_no_historical_release_ids() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    assert "20260531" not in source
    assert "var/simulation_release/latest.json" in source
