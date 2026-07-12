from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pytest

from tools.promote_semantic_model import (
    PromotionError,
    _model_is_installed,
    promote,
    validate_release,
    validate_provenance,
)


def _matrix(
    model: str = "candidate:latest",
    *,
    ollama_id: str = "sha256:accepted",
    dataset_sha256: str = "dataset-hash",
    contexts_sha256: str = "contexts-hash",
) -> dict[str, object]:
    return {
        "schema": "tfg.semantic-model-matrix.v1",
        "ok": True,
        "split": "test",
        "holdout_consumed": True,
        "selected_model": model,
        "source_snapshot": {"git": {"commit": "abc", "dirty": False}},
        "source_drift": False,
        "repetitions": 3,
        "cases_per_model": 6,
        "dataset_sha256": dataset_sha256,
        "contexts_sha256": contexts_sha256,
        "models": [
            {
                "model": model,
                "ollama_model_id": ollama_id,
                "model_drift": False,
                "gate": {"passed": True},
            }
        ],
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _release_evidence(tmp_path: Path) -> dict[str, object]:
    gguf = tmp_path / "candidate.gguf"
    gguf.write_bytes(b"trained-qwen3-gguf")
    dataset = tmp_path / "eval.jsonl"
    dataset.write_text(
        "".join(
            json.dumps(row, sort_keys=True) + "\n"
            for row in (
                {"id": "train-1", "split": "train", "text": "train"},
                {"id": "dev-1", "split": "dev", "text": "dev"},
                {"id": "test-1", "split": "test", "text": "test one"},
                {"id": "test-2", "split": "test", "text": "test two"},
            )
        ),
        encoding="utf-8",
    )
    contexts = tmp_path / "contexts.json"
    contexts.write_text('{"contexts": {}}\n', encoding="utf-8")
    sft_train = tmp_path / "sft-train.jsonl"
    sft_train.write_text('{"text": "train"}\n', encoding="utf-8")
    sft_dev = tmp_path / "sft-dev.jsonl"
    sft_dev.write_text('{"text": "dev"}\n', encoding="utf-8")
    corpus_path = tmp_path / "corpus.json"
    corpus = {
        "artifacts": {
            "dataset": str(dataset),
            "dataset_sha256": _sha256(dataset),
            "contexts": str(contexts),
            "contexts_sha256": _sha256(contexts),
            "sft_train": str(sft_train),
            "sft_train_sha256": _sha256(sft_train),
            "sft_dev": str(sft_dev),
            "sft_dev_sha256": _sha256(sft_dev),
        },
        "audit": {"counts": {"split": {"test": 2}}},
    }
    corpus_path.write_text(json.dumps(corpus), encoding="utf-8")
    git = {"commit": "abc", "dirty": False}
    training = {
        "schema": "tfg.semantic-model-training.v1",
        "ok": True,
        "source_drift": False,
        "preflight": {
            "git": git,
            "corpus_manifest_sha256": _sha256(corpus_path),
        },
        "ending_git": git,
        "gguf_files": [
            {
                "path": str(gguf),
                "sha256": _sha256(gguf),
                "size_bytes": gguf.stat().st_size,
            }
        ],
    }
    registration = {
        "schema": "tfg.semantic_local_model_prepare.v2",
        "ok": True,
        "registration_executed": True,
        "model_name": "candidate:latest",
        "model_path": str(gguf),
        "model_sha256": _sha256(gguf),
        "ollama_model_id": "sha256:accepted",
    }
    return {
        "gguf": gguf,
        "corpus_path": corpus_path,
        "corpus": corpus,
        "matrix": _matrix(
            dataset_sha256=_sha256(dataset),
            contexts_sha256=_sha256(contexts),
        ),
        "training": training,
        "registration": registration,
    }


def test_release_validation_requires_exact_clean_holdout() -> None:
    validate_release(
        matrix=_matrix(), model_name="candidate:latest", require_clean_git=True
    )

    failures = (
        {"split": "dev"},
        {"holdout_consumed": False},
        {"ok": False},
        {"selected_model": "other:latest"},
        {"source_snapshot": {"git": {"dirty": True}}},
        {"source_drift": True},
        {"repetitions": 1},
    )
    for mutation in failures:
        matrix = _matrix()
        matrix.update(mutation)
        with pytest.raises(PromotionError):
            validate_release(
                matrix=matrix,
                model_name="candidate:latest",
                require_clean_git=True,
            )


def test_dry_run_validates_evidence_without_writing_runtime_env(tmp_path: Path) -> None:
    evidence = _release_evidence(tmp_path)
    matrix_path = tmp_path / "matrix.json"
    training_path = tmp_path / "training.json"
    registration_path = tmp_path / "registration.json"
    env_path = tmp_path / "runtime.env"
    matrix_path.write_text(json.dumps(evidence["matrix"]), encoding="utf-8")
    training_path.write_text(json.dumps(evidence["training"]), encoding="utf-8")
    registration_path.write_text(json.dumps(evidence["registration"]), encoding="utf-8")
    args = argparse.Namespace(
        matrix=matrix_path,
        training_manifest=training_path,
        registration_report=registration_path,
        corpus_manifest=evidence["corpus_path"],
        model_name="candidate:latest",
        endpoint="http://127.0.0.1:11434/api/chat",
        keep_alive="30m",
        timeout_seconds=3.0,
        env_file=env_path,
        report=tmp_path / "promotion.json",
        execute=False,
    )

    report = promote(args)

    assert report["ok"] is True
    assert report["executed"] is False
    assert report["execution_boundary"]["may_publish_ros"] is False
    assert report["ollama_model_id"] == "sha256:accepted"
    assert report["gguf_sha256"] == _sha256(evidence["gguf"])
    assert not env_path.exists()


@pytest.mark.parametrize(
    "mutation",
    ("registration_hash", "ollama_id", "dataset_hash", "source_commit"),
)
def test_provenance_rejects_artifact_or_corpus_substitution(
    tmp_path: Path, mutation: str
) -> None:
    evidence = _release_evidence(tmp_path)
    matrix = evidence["matrix"]
    training = evidence["training"]
    registration = evidence["registration"]
    if mutation == "registration_hash":
        registration["model_sha256"] = "wrong"
    elif mutation == "ollama_id":
        matrix["models"][0]["ollama_model_id"] = "sha256:other"
    elif mutation == "dataset_hash":
        matrix["dataset_sha256"] = "wrong"
    else:
        matrix["source_snapshot"]["git"]["commit"] = "other"

    with pytest.raises(PromotionError):
        validate_provenance(
            matrix=matrix,
            training=training,
            registration=registration,
            corpus=evidence["corpus"],
            model_name="candidate:latest",
            corpus_manifest_path=evidence["corpus_path"],
            is_ancestor=lambda _ancestor, _descendant: False,
        )


def test_provenance_accepts_clean_descendant_runtime_evaluation(tmp_path: Path) -> None:
    evidence = _release_evidence(tmp_path)
    matrix = evidence["matrix"]
    matrix["source_snapshot"]["git"]["commit"] = "runtime-descendant"

    ollama_id, gguf_sha256, lineage = validate_provenance(
        matrix=matrix,
        training=evidence["training"],
        registration=evidence["registration"],
        corpus=evidence["corpus"],
        model_name="candidate:latest",
        corpus_manifest_path=evidence["corpus_path"],
        is_ancestor=lambda ancestor, descendant: (
            ancestor == "abc" and descendant == "runtime-descendant"
        ),
    )

    assert ollama_id == "sha256:accepted"
    assert gguf_sha256 == _sha256(evidence["gguf"])
    assert lineage["mode"] == "direct"


def test_promotion_accepts_only_exact_or_latest_ollama_alias() -> None:
    installed = {"candidate:latest", "other:4b"}

    assert _model_is_installed("candidate", installed) is True
    assert _model_is_installed("other:4b", installed) is True
    assert _model_is_installed("other", installed) is False
