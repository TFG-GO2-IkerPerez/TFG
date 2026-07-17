from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import run_semantic_release_controller as release


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _dev_matrix(model: str = "candidate-balanced") -> dict[str, object]:
    return {
        "schema": "tfg.semantic-model-matrix.v1",
        "ok": True,
        "split": "dev",
        "holdout_consumed": False,
        "source_drift": False,
        "selected_model": model,
        "source_snapshot": {"git": {"commit": "evaluation", "dirty": False}},
        "promotion_contract": {"max_p95_ms": 3210.0},
    }


def _test_matrix(model: str = "candidate-balanced") -> dict[str, object]:
    return {
        "schema": "tfg.semantic-model-matrix.v1",
        "ok": True,
        "split": "test",
        "holdout_consumed": True,
        "source_drift": False,
        "selected_model": model,
    }


def test_dev_selection_requires_hash_exact_passing_evidence(tmp_path: Path) -> None:
    matrix_path = tmp_path / "matrix-dev.json"
    _write_json(matrix_path, _dev_matrix())
    manifest = {
        "matrix": {
            "path": str(matrix_path),
            "sha256": release._sha256(matrix_path),
        }
    }

    matrix, selected_path, model = release.validate_dev_matrix(manifest, tmp_path)

    assert matrix["split"] == "dev"
    assert selected_path == matrix_path
    assert model == "candidate-balanced"

    matrix_path.write_text(matrix_path.read_text(encoding="utf-8") + "\n")
    with pytest.raises(release.ReleaseError, match="hash"):
        release.validate_dev_matrix(manifest, tmp_path)


@pytest.mark.parametrize(
    "mutation",
    (
        {"ok": False},
        {"selected_model": None},
        {"holdout_consumed": True},
        {"source_drift": True},
        {"source_snapshot": {"git": {"commit": "evaluation", "dirty": True}}},
        {"source_snapshot": {"git": {"commit": "", "dirty": False}}},
    ),
)
def test_dev_selection_fails_closed(
    tmp_path: Path, mutation: dict[str, object]
) -> None:
    matrix = _dev_matrix()
    matrix.update(mutation)
    path = tmp_path / "matrix-dev.json"
    _write_json(path, matrix)
    manifest = {"matrix": {"path": str(path), "sha256": release._sha256(path)}}

    with pytest.raises(release.ReleaseError, match="development gate"):
        release.validate_dev_matrix(manifest, tmp_path)


def test_selected_model_must_have_one_profile() -> None:
    profile = {
        "model_name": "candidate-balanced",
        "training_manifest": "/tmp/training.json",
    }
    manifest = {"profiles": {"balanced": profile}}

    name, selected = release.select_profile(manifest, "candidate-balanced")

    assert name == "balanced"
    assert selected is profile
    manifest["profiles"]["duplicate"] = dict(profile)  # type: ignore[index]
    with pytest.raises(release.ReleaseError, match="exactly one"):
        release.select_profile(manifest, "candidate-balanced")


def test_partial_holdout_is_never_replayed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    progress = tmp_path / "reports" / "candidate-balanced__test.progress.json"
    _write_json(progress, {"complete": False, "completed": 1})
    monkeypatch.setattr(
        release,
        "_run_logged",
        lambda *_args, **_kwargs: pytest.fail("holdout must not be replayed"),
    )

    with pytest.raises(release.ReleaseError, match="replay is forbidden"):
        release.run_holdout(
            state_root=tmp_path,
            model="candidate-balanced",
            dev_matrix=_dev_matrix(),
            dataset_path=tmp_path / "eval.jsonl",
            contexts_path=tmp_path / "contexts.json",
            report_path=tmp_path / "release.json",
            report={"schema": release.SCHEMA},
        )


def test_holdout_is_full_frozen_single_model_three_repetitions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_run(command: list[str], *, log_path: Path) -> int:
        del log_path
        assert command[command.index("--model") + 1] == "candidate-balanced"
        assert command[command.index("--split") + 1] == "test"
        assert command[command.index("--repetitions") + 1] == "3"
        assert command[command.index("--max-p95-ms") + 1] == "3210.0"
        assert "--allow-holdout" in command
        assert command[command.index("--dataset") + 1] == str(dataset_path)
        assert command[command.index("--contexts") + 1] == str(contexts_path)
        assert "--max-cases" not in command
        assert "--pull-missing" not in command
        output = Path(command[command.index("--output") + 1])
        _write_json(output, _test_matrix())
        return 0

    monkeypatch.setattr(release, "_run_logged", fake_run)
    dataset_path = tmp_path / "eval.jsonl"
    contexts_path = tmp_path / "contexts.json"
    report_path = tmp_path / "release.json"
    result = release.run_holdout(
        state_root=tmp_path,
        model="candidate-balanced",
        dev_matrix=_dev_matrix(),
        dataset_path=dataset_path,
        contexts_path=contexts_path,
        report_path=report_path,
        report={"schema": release.SCHEMA},
    )

    assert result == tmp_path / "matrix-test.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["holdout_matrix_sha256"] == release._sha256(result)


def test_controller_loads_only_hash_sealed_explicit_corpus(tmp_path: Path) -> None:
    state_root = tmp_path / "campaign"
    state_root.mkdir()
    dataset = state_root / "eval-v7.jsonl"
    contexts = state_root / "contexts.json"
    dev_matrix = state_root / "matrix-dev.json"
    dataset.write_text('{"id":"case","split":"test"}\n', encoding="utf-8")
    contexts.write_text('{"contexts":{}}\n', encoding="utf-8")
    _write_json(dev_matrix, _dev_matrix())
    corpus = state_root / "manifest-v7.json"
    _write_json(
        corpus,
        {
            "artifacts": {
                "dataset": str(dataset),
                "dataset_sha256": release._sha256(dataset),
                "contexts": str(contexts),
                "contexts_sha256": release._sha256(contexts),
            }
        },
    )
    contract = state_root / "campaign_contract.json"
    _write_json(
        contract,
        {
            "schema": "tfg.semantic-evaluation-campaign-contract.v1",
            "campaign": "candidate-v7",
            "selected_model": "candidate-balanced",
            "holdout_consumed": False,
            "dev_matrix_sha256": release._sha256(dev_matrix),
            "corpus_manifest": str(corpus),
            "corpus_manifest_sha256": release._sha256(corpus),
        },
    )
    manifest = {
        "campaign": "candidate-v7",
        "contract": str(contract),
        "contract_sha256": release._sha256(contract),
    }

    selected = release.load_evaluation_inputs(
        manifest=manifest,
        state_root=state_root,
        dev_matrix_path=dev_matrix,
        selected_model="candidate-balanced",
    )

    assert selected == (corpus, dataset, contexts)
    dataset.write_text("changed\n", encoding="utf-8")
    with pytest.raises(release.ReleaseError, match="artifact changed"):
        release.load_evaluation_inputs(
            manifest=manifest,
            state_root=state_root,
            dev_matrix_path=dev_matrix,
            selected_model="candidate-balanced",
        )


def test_wait_for_campaign_records_the_terminal_status(tmp_path: Path) -> None:
    manifest_path = tmp_path / "campaign_manifest.json"
    report_path = tmp_path / "release-controller.json"
    _write_json(manifest_path, {"status": "complete", "ok": True})

    manifest = release.wait_for_campaign(
        manifest_path,
        report_path,
        {"schema": release.SCHEMA},
        poll_seconds=0.01,
    )

    assert manifest["status"] == "complete"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["status"] == "campaign_complete"
    assert report["campaign_status"] == "complete"


def test_interrupted_campaign_is_retryable_after_host_restart(tmp_path: Path) -> None:
    manifest_path = tmp_path / "campaign_manifest.json"
    report_path = tmp_path / "release-controller.json"
    _write_json(
        manifest_path,
        {"status": "interrupted", "ok": False, "error": "operator_interrupt"},
    )

    with pytest.raises(release.TransientReleaseError, match="interrupted"):
        release.wait_for_campaign(
            manifest_path,
            report_path,
            {"schema": release.SCHEMA},
            poll_seconds=0.01,
        )


def test_failed_campaign_remains_a_definitive_release_block(tmp_path: Path) -> None:
    manifest_path = tmp_path / "campaign_manifest.json"
    report_path = tmp_path / "release-controller.json"
    _write_json(
        manifest_path,
        {"status": "failed", "ok": False, "error": "invalid_training_evidence"},
    )

    with pytest.raises(release.ReleaseError, match="failed"):
        release.wait_for_campaign(
            manifest_path,
            report_path,
            {"schema": release.SCHEMA},
            poll_seconds=0.01,
        )


def test_systemd_release_controller_is_persistent_and_non_actuating() -> None:
    root = Path(__file__).resolve().parents[1]
    manager = (root / "scripts" / "semantic_training_campaign.sh").read_text(
        encoding="utf-8"
    )
    training_unit = (root / "systemd" / "tfg-semantic-campaign@.service").read_text(
        encoding="utf-8"
    )
    release_unit = (root / "systemd" / "tfg-semantic-release@.service").read_text(
        encoding="utf-8"
    )
    controller = (root / "tools" / "run_semantic_release_controller.py").read_text(
        encoding="utf-8"
    )

    assert "hri-qwen3-1.7b-v6" in manager
    assert 'sudo systemctl enable --now "${unit}" "${release_unit}"' in manager
    assert 'sudo systemctl enable --now "${release_unit}"' in manager
    assert "retained training will not run again" in manager
    assert "enable-linger" not in manager
    assert "systemctl --user" not in manager
    assert "--allow-holdout" not in training_unit
    assert "tools/run_semantic_campaign_guard.py" in training_unit
    assert "User=__TFG_SERVICE_USER__" in training_unit
    assert "WorkingDirectory=__TFG_REPO_ROOT__" in training_unit
    assert "/home/tfgold" not in training_unit
    assert 'source "$repo_root/scripts/lib/systemd_unit_renderer.sh"' in manager
    assert "tfg_install_systemd_unit_template" in manager
    assert "WantedBy=multi-user.target" in training_unit
    assert "--allow-holdout" in controller
    assert '"3"' in controller
    assert "--pull-missing" not in controller
    assert "smoke_semantic_local_model_live.sh" in controller
    assert "Restart=on-failure" in release_unit
    assert "SuccessExitStatus=2" in release_unit
    assert "RestartPreventExitStatus=2 130" in release_unit
    assert 'test "$status" != promoted && test "$status" != blocked' in release_unit
    assert "KillMode=control-group" in release_unit
    assert "PrivateTmp=true" in release_unit
    assert "run_semantic_release_controller.py %i" in release_unit
    assert "After=tfg-semantic-campaign@%i.service" in release_unit
    assert "ollama.service" in release_unit
    assert "After=default.target" not in training_unit
