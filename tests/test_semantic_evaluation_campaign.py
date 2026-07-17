from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.seal_semantic_evaluation_campaign import (
    EvaluationCampaignError,
    build_evaluation_campaign,
)


def _write(path: Path, payload: dict[str, object]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _sha(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> Path:
    path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    return path


def _evidence(tmp_path: Path) -> dict[str, Path]:
    dataset = _write_jsonl(
        tmp_path / "eval.jsonl",
        [
            {"id": "train-1", "split": "train", "text": "train"},
            {"id": "dev-1", "split": "dev", "text": "dev one"},
            {"id": "dev-2", "split": "dev", "text": "dev two"},
            {"id": "test-1", "split": "test", "text": "test"},
        ],
    )
    contexts = _write(tmp_path / "contexts.json", {"contexts": {}})
    sft_train = _write_jsonl(tmp_path / "sft-train.jsonl", [{"text": "train"}])
    sft_dev = _write_jsonl(tmp_path / "sft-dev.jsonl", [{"text": "dev"}])
    corpus = _write(
        tmp_path / "corpus.json",
        {
            "artifacts": {
                "dataset": str(dataset),
                "dataset_sha256": _sha(dataset),
                "contexts": str(contexts),
                "contexts_sha256": _sha(contexts),
                "sft_train": str(sft_train),
                "sft_train_sha256": _sha(sft_train),
                "sft_dev": str(sft_dev),
                "sft_dev_sha256": _sha(sft_dev),
            },
            "audit": {"counts": {"split": {"dev": 2}}},
        },
    )
    training = _write(
        tmp_path / "training.json",
        {
            "schema": "tfg.semantic-model-training.v1",
            "ok": True,
            "source_drift": False,
            "preflight": {
                "git": {"commit": "train-commit", "dirty": False},
                "corpus_manifest_sha256": _sha(corpus),
            },
        },
    )
    registration = _write(
        tmp_path / "registration.json",
        {
            "schema": "tfg.semantic_local_model_prepare.v2",
            "ok": True,
            "registration_executed": True,
            "model_name": "candidate-final",
            "ollama_model_id": "sha256:model",
        },
    )
    source = _write(
        tmp_path / "source-manifest.json",
        {
            "campaign": "source-v5",
            "status": "complete",
            "ok": True,
            "profiles": {
                "final": {
                    "model_name": "candidate-final",
                    "training_manifest": str(training),
                    "registration_report": str(registration),
                }
            },
        },
    )
    matrix = _write(
        tmp_path / "matrix-dev.json",
        {
            "schema": "tfg.semantic-model-matrix.v1",
            "ok": True,
            "split": "dev",
            "holdout_consumed": False,
            "source_drift": False,
            "selected_model": "candidate-final",
            "source_snapshot": {"git": {"commit": "evaluation-commit", "dirty": False}},
            "dataset_sha256": _sha(dataset),
            "contexts_sha256": _sha(contexts),
            "repetitions": 2,
            "cases_per_model": 4,
            "models": [
                {
                    "model": "candidate-final",
                    "ollama_model_id": "sha256:model",
                    "model_drift": False,
                    "gate": {"passed": True},
                }
            ],
        },
    )
    return {
        "corpus": corpus,
        "training": training,
        "registration": registration,
        "source": source,
        "matrix": matrix,
    }


def test_existing_artifact_can_be_sealed_at_a_clean_descendant(tmp_path: Path) -> None:
    evidence = _evidence(tmp_path)

    contract, manifest = build_evaluation_campaign(
        campaign="candidate-v5-runtime",
        source_manifest_path=evidence["source"],
        matrix_path=evidence["matrix"],
        corpus_manifest_path=evidence["corpus"],
        current_commit="evaluation-commit",
        current_clean=True,
        is_ancestor=lambda ancestor, descendant: (
            ancestor == "train-commit" and descendant == "evaluation-commit"
        ),
    )

    assert contract["training_source_commit"] == "train-commit"
    assert contract["evaluation_source_commit"] == "evaluation-commit"
    assert contract["holdout_consumed"] is False
    assert manifest["status"] == "complete"
    assert manifest["matrix"]["dev_gate_passed"] is True
    assert manifest["profiles"]["final"]["model_name"] == "candidate-final"


@pytest.mark.parametrize(
    ("current_clean", "ancestor"),
    ((False, True), (True, False)),
)
def test_evaluation_campaign_rejects_dirty_or_unrelated_source(
    tmp_path: Path, current_clean: bool, ancestor: bool
) -> None:
    evidence = _evidence(tmp_path)

    with pytest.raises(EvaluationCampaignError):
        build_evaluation_campaign(
            campaign="candidate-v5-runtime",
            source_manifest_path=evidence["source"],
            matrix_path=evidence["matrix"],
            corpus_manifest_path=evidence["corpus"],
            current_commit="evaluation-commit",
            current_clean=current_clean,
            is_ancestor=lambda _ancestor, _descendant: ancestor,
        )


def test_evaluation_campaign_rejects_model_artifact_substitution(
    tmp_path: Path,
) -> None:
    evidence = _evidence(tmp_path)
    matrix = json.loads(evidence["matrix"].read_text(encoding="utf-8"))
    matrix["models"][0]["ollama_model_id"] = "sha256:other"
    _write(evidence["matrix"], matrix)

    with pytest.raises(EvaluationCampaignError, match="different model artifact"):
        build_evaluation_campaign(
            campaign="candidate-v5-runtime",
            source_manifest_path=evidence["source"],
            matrix_path=evidence["matrix"],
            corpus_manifest_path=evidence["corpus"],
            current_commit="evaluation-commit",
            current_clean=True,
            is_ancestor=lambda _ancestor, _descendant: True,
        )
