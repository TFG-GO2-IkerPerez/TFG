from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.semantic_corpus_lineage import (
    CorpusLineageError,
    sha256_file,
    split_digest,
    validate_frozen_corpus_lineage,
)


def _jsonl(path: Path, rows: list[dict[str, object]]) -> Path:
    path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    return path


def _manifest(
    root: Path, name: str, rows: list[dict[str, object]]
) -> tuple[Path, dict[str, object]]:
    dataset = _jsonl(root / f"{name}.jsonl", rows)
    contexts = root / "contexts.json"
    sft_train = root / "sft-train.jsonl"
    sft_dev = root / "sft-dev.jsonl"
    if not contexts.exists():
        contexts.write_text('{"contexts": {}}\n', encoding="utf-8")
        sft_train.write_text('{"text": "train"}\n', encoding="utf-8")
        sft_dev.write_text('{"text": "dev"}\n', encoding="utf-8")
    payload: dict[str, object] = {
        "artifacts": {
            "dataset": str(dataset),
            "dataset_sha256": sha256_file(dataset),
            "contexts": str(contexts),
            "contexts_sha256": sha256_file(contexts),
            "sft_train": str(sft_train),
            "sft_train_sha256": sha256_file(sft_train),
            "sft_dev": str(sft_dev),
            "sft_dev_sha256": sha256_file(sft_dev),
        }
    }
    path = root / f"{name}-manifest.json"
    path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    return path, payload


def _rows(test_id: str, test_text: str) -> list[dict[str, object]]:
    return [
        {"id": "train-1", "split": "train", "text": "train"},
        {"id": "dev-1", "split": "dev", "text": "dev"},
        {"id": test_id, "split": "test", "text": test_text},
    ]


def _derived(
    root: Path,
    parent_path: Path,
    parent_rows: list[dict[str, object]],
    derived_rows: list[dict[str, object]],
) -> tuple[Path, dict[str, object]]:
    path, payload = _manifest(root, "derived", derived_rows)
    payload["derived_from"] = {
        "kind": "test_holdout_rotation",
        "manifest": str(parent_path),
        "manifest_sha256": sha256_file(parent_path),
    }
    payload["holdout_rotation"] = {
        "test_only": True,
        "train_dev_unchanged": True,
        "source_test_cases": 1,
        "rotated_test_cases": 1,
        "source_test_sha256": split_digest(parent_rows, "test"),
        "rotated_test_sha256": split_digest(derived_rows, "test"),
        "train_sha256": split_digest(derived_rows, "train"),
        "dev_sha256": split_digest(derived_rows, "dev"),
    }
    path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    return path, payload


def test_direct_and_test_only_derived_corpora_are_accepted(tmp_path: Path) -> None:
    parent_rows = _rows("test-v6", "frase v6")
    parent_path, parent = _manifest(tmp_path, "parent", parent_rows)
    parent_hash = sha256_file(parent_path)

    direct = validate_frozen_corpus_lineage(
        corpus_manifest_path=parent_path,
        corpus=parent,
        expected_training_manifest_sha256=parent_hash,
    )
    assert direct["mode"] == "direct"

    derived_rows = _rows("test-v7", "frase totalmente nueva v7")
    derived_path, derived = _derived(tmp_path, parent_path, parent_rows, derived_rows)
    lineage = validate_frozen_corpus_lineage(
        corpus_manifest_path=derived_path,
        corpus=derived,
        expected_training_manifest_sha256=parent_hash,
    )
    assert lineage["mode"] == "test_holdout_rotation"
    assert lineage["rotated_test_cases"] == 1


@pytest.mark.parametrize("mutation", ("train", "reused_id", "reused_text", "proof"))
def test_derived_corpus_fails_closed_on_contamination(
    tmp_path: Path, mutation: str
) -> None:
    parent_rows = _rows("test-v6", "frase v6")
    parent_path, _parent = _manifest(tmp_path, "parent", parent_rows)
    derived_rows = _rows("test-v7", "frase totalmente nueva v7")
    if mutation == "train":
        derived_rows[0]["text"] = "changed training"
    elif mutation == "reused_id":
        derived_rows[-1]["id"] = "test-v6"
    elif mutation == "reused_text":
        derived_rows[-1]["text"] = "frase v6"
    derived_path, derived = _derived(tmp_path, parent_path, parent_rows, derived_rows)
    if mutation == "proof":
        derived["holdout_rotation"]["rotated_test_cases"] = 99  # type: ignore[index]
        derived_path.write_text(json.dumps(derived, sort_keys=True), encoding="utf-8")

    with pytest.raises(CorpusLineageError):
        validate_frozen_corpus_lineage(
            corpus_manifest_path=derived_path,
            corpus=derived,
            expected_training_manifest_sha256=sha256_file(parent_path),
        )
