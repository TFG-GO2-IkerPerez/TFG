from __future__ import annotations

from pathlib import Path

from tools.run_semantic_evaluation_release import passing_dev_matrix


ROOT = Path(__file__).resolve().parents[1]


def _matrix() -> dict[str, object]:
    return {
        "schema": "tfg.semantic-model-matrix.v1",
        "split": "dev",
        "holdout_consumed": False,
        "source_drift": False,
        "ok": True,
        "selected_model": "candidate-v8",
        "source_snapshot": {"git": {"commit": "evaluation-commit", "dirty": False}},
    }


def test_passing_dev_matrix_is_bound_to_model_and_clean_commit() -> None:
    matrix = _matrix()

    assert passing_dev_matrix(
        matrix, model="candidate-v8", evaluation_commit="evaluation-commit"
    )
    assert not passing_dev_matrix(
        matrix, model="candidate-other", evaluation_commit="evaluation-commit"
    )
    assert not passing_dev_matrix(
        matrix, model="candidate-v8", evaluation_commit="other-commit"
    )


def test_passing_dev_matrix_rejects_holdout_or_source_drift() -> None:
    holdout = _matrix()
    holdout["split"] = "test"
    drift = _matrix()
    drift["source_drift"] = True

    assert not passing_dev_matrix(
        holdout, model="candidate-v8", evaluation_commit="evaluation-commit"
    )
    assert not passing_dev_matrix(
        drift, model="candidate-v8", evaluation_commit="evaluation-commit"
    )


def test_persistent_evaluation_service_has_bounded_retry_and_shutdown() -> None:
    unit = (ROOT / "systemd" / "tfg-semantic-evaluation@.service").read_text(
        encoding="utf-8"
    )
    manager = (ROOT / "scripts" / "semantic_evaluation_campaign.sh").read_text(
        encoding="utf-8"
    )
    monitor = (ROOT / "scripts" / "monitor_tfg_background_jobs.sh").read_text(
        encoding="utf-8"
    )

    assert "Restart=on-failure" in unit
    assert "RestartPreventExitStatus=2 130" in unit
    assert "KillMode=control-group" in unit
    assert "EnvironmentFile=" in unit
    assert "User=__TFG_SERVICE_USER__" in unit
    assert "WorkingDirectory=__TFG_REPO_ROOT__" in unit
    assert "/home/tfgold" not in unit
    assert 'source "$repo_root/scripts/lib/systemd_unit_renderer.sh"' in manager
    assert 'unit_dir="$(tfg_systemd_unit_dir)"' in manager
    assert "tfg_install_systemd_unit_template" in manager
    assert "install)" in manager
    assert "enable --now" in manager
    assert "evaluation environment is immutable" in manager
    assert "tfg-semantic-evaluation@" in monitor
    assert "evaluation-controller.json" in monitor
