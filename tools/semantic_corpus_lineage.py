"""Validate direct or test-only-derived semantic corpus provenance."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


class CorpusLineageError(ValueError):
    """Raised when a corpus cannot be tied to the frozen training corpus."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_object(path: Path, label: str) -> dict[str, Any]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise CorpusLineageError(f"{label} not found: {resolved}")
    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CorpusLineageError(f"invalid {label}: {resolved}: {exc}") from exc
    if not isinstance(payload, dict):
        raise CorpusLineageError(f"{label} must be a JSON object")
    return payload


def load_jsonl(path: Path, label: str) -> list[dict[str, Any]]:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise CorpusLineageError(f"{label} not found: {resolved}")
    rows: list[dict[str, Any]] = []
    try:
        for line_number, raw in enumerate(
            resolved.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if not raw.strip():
                continue
            row = json.loads(raw)
            if not isinstance(row, dict):
                raise CorpusLineageError(
                    f"{label} line {line_number} must be a JSON object"
                )
            rows.append(row)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CorpusLineageError(f"invalid {label}: {resolved}: {exc}") from exc
    return rows


def split_digest(rows: list[dict[str, Any]], split: str) -> str:
    payload = "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
        for row in rows
        if row.get("split") == split
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _split_rows(rows: list[dict[str, Any]], split: str) -> list[dict[str, Any]]:
    return [row for row in rows if row.get("split") == split]


def _artifact_path(manifest_path: Path, artifacts: dict[str, Any], key: str) -> Path:
    raw = str(artifacts.get(key) or "")
    if not raw:
        raise CorpusLineageError(f"corpus artifact path is missing: {key}")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = manifest_path.parent / path
    return path.resolve()


def _verify_artifact(manifest_path: Path, artifacts: dict[str, Any], key: str) -> Path:
    path = _artifact_path(manifest_path, artifacts, key)
    expected = str(artifacts.get(f"{key}_sha256") or "")
    if not path.is_file() or not expected or sha256_file(path) != expected:
        raise CorpusLineageError(f"corpus artifact is missing or changed: {key}")
    return path


def validate_frozen_corpus_lineage(
    *,
    corpus_manifest_path: Path,
    corpus: dict[str, Any],
    expected_training_manifest_sha256: str,
) -> dict[str, Any]:
    """Prove that a corpus is direct training data or a test-only rotation."""

    manifest_path = corpus_manifest_path.expanduser().resolve()
    if not expected_training_manifest_sha256:
        raise CorpusLineageError("training corpus manifest hash is missing")
    artifacts = corpus.get("artifacts")
    if not isinstance(artifacts, dict):
        raise CorpusLineageError("corpus artifacts must be an object")
    for key in ("dataset", "contexts", "sft_train", "sft_dev"):
        _verify_artifact(manifest_path, artifacts, key)

    current_hash = sha256_file(manifest_path)
    if current_hash == expected_training_manifest_sha256:
        return {"mode": "direct", "training_manifest_sha256": current_hash}

    derived = corpus.get("derived_from")
    rotation = corpus.get("holdout_rotation")
    if not isinstance(derived, dict) or not isinstance(rotation, dict):
        raise CorpusLineageError(
            "corpus differs from training without derivation proof"
        )
    if (
        derived.get("kind") != "test_holdout_rotation"
        or rotation.get("test_only") is not True
        or rotation.get("train_dev_unchanged") is not True
    ):
        raise CorpusLineageError("derived corpus is not a test-only rotation")

    parent_path = Path(str(derived.get("manifest") or "")).expanduser().resolve()
    parent_hash = str(derived.get("manifest_sha256") or "")
    if (
        parent_hash != expected_training_manifest_sha256
        or not parent_path.is_file()
        or sha256_file(parent_path) != parent_hash
    ):
        raise CorpusLineageError("derived corpus parent is not the training corpus")
    parent = load_object(parent_path, "parent corpus manifest")
    parent_artifacts = parent.get("artifacts")
    if not isinstance(parent_artifacts, dict):
        raise CorpusLineageError("parent corpus artifacts must be an object")
    for key in ("dataset", "contexts", "sft_train", "sft_dev"):
        _verify_artifact(parent_path, parent_artifacts, key)
    for key in ("contexts", "sft_train", "sft_dev"):
        if artifacts.get(f"{key}_sha256") != parent_artifacts.get(f"{key}_sha256"):
            raise CorpusLineageError(f"derived corpus changed frozen artifact: {key}")

    parent_rows = load_jsonl(
        _artifact_path(parent_path, parent_artifacts, "dataset"), "parent dataset"
    )
    derived_rows = load_jsonl(
        _artifact_path(manifest_path, artifacts, "dataset"), "derived dataset"
    )
    for split in ("train", "dev"):
        if split_digest(parent_rows, split) != split_digest(derived_rows, split):
            raise CorpusLineageError(f"derived corpus changed frozen split: {split}")
    parent_test = _split_rows(parent_rows, "test")
    derived_test = _split_rows(derived_rows, "test")
    parent_test_ids = {str(row.get("id") or "") for row in parent_test}
    derived_test_ids = {str(row.get("id") or "") for row in derived_test}
    parent_test_texts = {str(row.get("text") or "").strip() for row in parent_test}
    derived_test_texts = {str(row.get("text") or "").strip() for row in derived_test}
    if (
        not parent_test_ids
        or "" in parent_test_ids
        or "" in derived_test_ids
        or len(parent_test_ids) != len(parent_test)
        or len(derived_test_ids) != len(derived_test)
        or len(parent_test_ids) != len(derived_test_ids)
        or parent_test_ids.intersection(derived_test_ids)
        or "" in parent_test_texts
        or "" in derived_test_texts
        or parent_test_texts.intersection(derived_test_texts)
        or split_digest(parent_rows, "test") == split_digest(derived_rows, "test")
    ):
        raise CorpusLineageError("derived test split was not completely rotated")
    declared = {
        "source_test_sha256": split_digest(parent_rows, "test"),
        "rotated_test_sha256": split_digest(derived_rows, "test"),
        "train_sha256": split_digest(derived_rows, "train"),
        "dev_sha256": split_digest(derived_rows, "dev"),
        "source_test_cases": len(parent_test),
        "rotated_test_cases": len(derived_test),
    }
    if any(rotation.get(key) != value for key, value in declared.items()):
        raise CorpusLineageError(
            "derived corpus rotation proof does not match artifacts"
        )
    return {
        "mode": "test_holdout_rotation",
        "training_manifest_sha256": parent_hash,
        "derived_manifest_sha256": current_hash,
        "rotated_test_cases": len(derived_test_ids),
    }
