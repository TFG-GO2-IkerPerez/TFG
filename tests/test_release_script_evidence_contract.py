from __future__ import annotations

from pathlib import Path
import subprocess


REPO_ROOT = Path(__file__).resolve().parents[1]
HRI_RELEASE = REPO_ROOT / "scripts" / "validate_hri_offline_release.sh"
GRAPHICAL_SMOKE = REPO_ROOT / "scripts" / "smoke_tfg_control_center_graphical.sh"


def test_hri_release_has_explicit_current_hri_contract_gates() -> None:
    content = HRI_RELEASE.read_text(encoding="utf-8")

    for check in (
        "semantic_interpreter_contract",
        "hri_command_ledger_contract",
        "go2_bridge_contract",
    ):
        assert check in content
    assert '"required_results": required_results' in content
    assert '"version": "2026.07.hri-offline-release-v2"' in content
    assert '"schema": "tfg.hri-offline-release.v2"' in content
    assert '"git_commit_present": git_commit_present' in content
    assert '"timestamps_fresh": timestamps_fresh' in content
    assert '"age_seconds": evidence_age_seconds' in content
    assert 'git_commit_current="$(git -C "$repo_root" rev-parse HEAD' in content
    assert 'record_result "$name" "TIMEOUT"' in content
    assert 'record_result "$name" "TERMINATED"' in content
    assert "next_heartbeat=$((SECONDS + heartbeat_s))" in content
    assert 'sleep "$heartbeat_s"' not in content


def test_graphical_smoke_persists_verified_stop_and_render_evidence() -> None:
    content = GRAPHICAL_SMOKE.read_text(encoding="utf-8")

    assert "write_verified_stop_evidence" in content
    assert '"emergency_stop_verified": true' in content
    assert '"runtime_stop_verified": true' in content
    assert 'status_by_name.get("emergency_stop_verified") == "PASS"' in content
    assert 'status_by_name.get("runtime_stop_verified") == "PASS"' in content
    assert "visual-render.png" in content
    assert "visual-render-pixels.json" in content
    assert '"schema": "tfg.control-center-graphical-evidence.v1"' in content
    assert 'stable_manifest = log_dir.parent / "latest.json"' in content
    assert '"sha256": hashlib.sha256(payload).hexdigest()' in content
    assert '"size_bytes": len(payload)' in content
    assert (
        'GRAPHICAL_EVIDENCE_LINK_FILE="${TFG_GRAPHICAL_EVIDENCE_LINK_FILE:-}"'
        in content
    )
    assert '"schema": "tfg.control-center-graphical-smoke.v2"' in content
    assert '"complete": integrity_ok' in content
    assert '"git_commit_present": git_commit_present' in content
    assert '"timestamps_fresh": timestamps_fresh' in content
    assert '"age_seconds": evidence_age_seconds' in content
    assert 'git_commit_current="$(git -C "$repo_root" rev-parse HEAD' in content


def test_graphical_smoke_embedded_python_blocks_compile() -> None:
    lines = GRAPHICAL_SMOKE.read_text(encoding="utf-8").splitlines()
    blocks: list[str] = []
    collecting = False
    current: list[str] = []
    for line in lines:
        if not collecting and "<<'PY'" in line:
            collecting = True
            current = []
            continue
        if collecting and line == "PY":
            blocks.append("\n".join(current) + "\n")
            collecting = False
            continue
        if collecting:
            current.append(line)

    assert not collecting, "heredoc Python sin terminador PY"
    assert blocks, "el smoke grafico debe contener bloques Python verificables"
    for index, source in enumerate(blocks, start=1):
        compile(source, f"smoke_tfg_control_center_graphical.py#{index}", "exec")


def test_release_evidence_scripts_have_valid_bash_syntax() -> None:
    simulation_release = REPO_ROOT / "scripts" / "validate_simulation_release.sh"

    for script in (simulation_release, GRAPHICAL_SMOKE):
        subprocess.run(["bash", "-n", str(script)], check=True, cwd=REPO_ROOT)
