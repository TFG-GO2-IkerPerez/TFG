#!/usr/bin/env python3
"""Derive a fresh test-only semantic corpus from a frozen training corpus."""

from __future__ import annotations

import argparse
import copy
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from .generate_semantic_interpreter_eval_corpus import (
        CORPUS_CODE_SOURCES,
        _audit,
        _file_hash,
        _json_hash,
        _read_object,
        _rotate_holdout_rows,
        _write_json,
        _write_jsonl,
    )
    from .semantic_corpus_lineage import (
        load_jsonl,
        sha256_file,
        split_digest,
        validate_frozen_corpus_lineage,
    )
except ImportError:  # pragma: no cover - direct script execution
    from generate_semantic_interpreter_eval_corpus import (
        CORPUS_CODE_SOURCES,
        _audit,
        _file_hash,
        _json_hash,
        _read_object,
        _rotate_holdout_rows,
        _write_json,
        _write_jsonl,
    )
    from semantic_corpus_lineage import (
        load_jsonl,
        sha256_file,
        split_digest,
        validate_frozen_corpus_lineage,
    )


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SPEC = (
    REPO_ROOT / "config" / "hri" / "semantic_interpreter_eval_families_es.json"
)
DEFAULT_GRAPH = REPO_ROOT / "config" / "hri" / "proactive_assistant_graph.json"
DEFAULT_SOURCE_MANIFEST = REPO_ROOT / "var" / "semantic" / "corpus" / "manifest.json"
DEFAULT_OUTPUT_DATASET = REPO_ROOT / "var" / "semantic" / "corpus" / "eval-v7.jsonl"
DEFAULT_OUTPUT_MANIFEST = REPO_ROOT / "var" / "semantic" / "corpus" / "manifest-v7.json"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _artifact_path(manifest_path: Path, artifacts: dict[str, Any], key: str) -> Path:
    path = Path(str(artifacts.get(key) or "")).expanduser()
    if not path.is_absolute():
        path = manifest_path.parent / path
    return path.resolve()


def build_rotation(
    *,
    source_manifest_path: Path,
    output_dataset_path: Path,
    output_manifest_path: Path,
    spec_path: Path,
    graph_path: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    source_manifest_path = source_manifest_path.expanduser().resolve()
    output_dataset_path = output_dataset_path.expanduser().resolve()
    output_manifest_path = output_manifest_path.expanduser().resolve()
    spec_path = spec_path.expanduser().resolve()
    graph_path = graph_path.expanduser().resolve()
    source = _read_object(source_manifest_path)
    source_hash = sha256_file(source_manifest_path)
    validate_frozen_corpus_lineage(
        corpus_manifest_path=source_manifest_path,
        corpus=source,
        expected_training_manifest_sha256=source_hash,
    )
    artifacts = source.get("artifacts")
    if not isinstance(artifacts, dict):
        raise ValueError("source corpus artifacts must be an object")
    source_dataset = _artifact_path(source_manifest_path, artifacts, "dataset")
    if (
        output_dataset_path == source_dataset
        or output_manifest_path == source_manifest_path
    ):
        raise ValueError("holdout rotation outputs must not overwrite source evidence")

    spec = _read_object(spec_path)
    graph = _read_object(graph_path)
    surfaces = {
        str(name): str(template) for name, template in spec["surface_variants"].items()
    }
    source_rows = load_jsonl(source_dataset, "source dataset")
    rotated_rows = _rotate_holdout_rows(source_rows, spec=spec, surfaces=surfaces)
    for split in ("train", "dev"):
        if split_digest(source_rows, split) != split_digest(rotated_rows, split):
            raise ValueError(f"holdout rotation changed frozen split: {split}")

    manifest = copy.deepcopy(source)
    manifest["version"] = spec.get("version")
    manifest["audit"] = _audit(rotated_rows, graph=graph, spec=spec)
    manifest["content_sha256"] = _json_hash(rotated_rows)
    manifest["created_at"] = _utc_now()
    manifest["derived_from"] = {
        "kind": "test_holdout_rotation",
        "manifest": str(source_manifest_path),
        "manifest_sha256": source_hash,
        "dataset": str(source_dataset),
        "dataset_sha256": str(artifacts.get("dataset_sha256") or ""),
    }
    revision = str(spec.get("holdout_rotation", {}).get("revision") or "")
    manifest["holdout_rotation"] = {
        "revision": revision,
        "test_only": True,
        "train_dev_unchanged": True,
        "source_test_cases": sum(row.get("split") == "test" for row in source_rows),
        "rotated_test_cases": sum(row.get("split") == "test" for row in rotated_rows),
        "source_test_sha256": split_digest(source_rows, "test"),
        "rotated_test_sha256": split_digest(rotated_rows, "test"),
        "train_sha256": split_digest(rotated_rows, "train"),
        "dev_sha256": split_digest(rotated_rows, "dev"),
    }
    manifest["sources"]["spec"] = str(spec_path)
    manifest["sources"]["spec_sha256"] = _file_hash(spec_path)
    code_sources = (
        *CORPUS_CODE_SOURCES,
        Path(__file__).resolve(),
        Path(__file__).with_name("semantic_corpus_lineage.py").resolve(),
    )
    manifest["sources"]["code"] = [
        {"path": str(path), "sha256": _file_hash(path)} for path in code_sources
    ]
    manifest["artifacts"]["dataset"] = str(output_dataset_path)
    manifest["artifacts"]["dataset_sha256"] = "pending"
    manifest["rotation_output_manifest"] = str(output_manifest_path)
    return rotated_rows, manifest


def execute(args: argparse.Namespace) -> dict[str, Any]:
    output_dataset = args.output_dataset.expanduser().resolve()
    output_manifest = args.output_manifest.expanduser().resolve()
    rows, manifest = build_rotation(
        source_manifest_path=args.source_manifest,
        output_dataset_path=output_dataset,
        output_manifest_path=output_manifest,
        spec_path=args.spec,
        graph_path=args.graph,
    )
    if args.execute:
        if output_dataset.exists() or output_manifest.exists():
            raise ValueError(
                "holdout rotation evidence already exists; refusing overwrite"
            )
        output_dataset.parent.mkdir(parents=True, exist_ok=True)
        output_manifest.parent.mkdir(parents=True, exist_ok=True)
        dataset_tmp = output_dataset.with_suffix(output_dataset.suffix + ".tmp")
        manifest_tmp = output_manifest.with_suffix(output_manifest.suffix + ".tmp")
        try:
            _write_jsonl(dataset_tmp, rows)
            manifest["artifacts"]["dataset_sha256"] = sha256_file(dataset_tmp)
            _write_json(manifest_tmp, manifest)
            os.replace(dataset_tmp, output_dataset)
            os.replace(manifest_tmp, output_manifest)
        finally:
            dataset_tmp.unlink(missing_ok=True)
            manifest_tmp.unlink(missing_ok=True)
        validate_frozen_corpus_lineage(
            corpus_manifest_path=output_manifest,
            corpus=manifest,
            expected_training_manifest_sha256=str(
                manifest["derived_from"]["manifest_sha256"]
            ),
        )
    return {
        "ok": True,
        "executed": bool(args.execute),
        "source_manifest": str(args.source_manifest.resolve()),
        "output_dataset": str(output_dataset),
        "output_manifest": str(output_manifest),
        "version": manifest.get("version"),
        "holdout_rotation": manifest.get("holdout_rotation"),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-manifest", type=Path, default=DEFAULT_SOURCE_MANIFEST)
    parser.add_argument("--output-dataset", type=Path, default=DEFAULT_OUTPUT_DATASET)
    parser.add_argument("--output-manifest", type=Path, default=DEFAULT_OUTPUT_MANIFEST)
    parser.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    parser.add_argument("--graph", type=Path, default=DEFAULT_GRAPH)
    parser.add_argument("--execute", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = execute(args)
    except (OSError, ValueError) as exc:
        print(f"[FAIL] {exc}")
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
