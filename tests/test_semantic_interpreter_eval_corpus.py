from __future__ import annotations

import json
from pathlib import Path

from tools.generate_semantic_interpreter_eval_corpus import generate


REPO_ROOT = Path(__file__).resolve().parents[1]


def _generate(root: Path) -> dict[str, object]:
    return generate(
        spec_path=REPO_ROOT
        / "config"
        / "hri"
        / "semantic_interpreter_eval_families_es.json",
        graph_path=REPO_ROOT / "config" / "hri" / "proactive_assistant_graph.json",
        context_path=REPO_ROOT
        / "config"
        / "hri"
        / "semantic_interpreter_benchmark_context.json",
        dataset_path=root / "eval.jsonl",
        contexts_path=root / "contexts.json",
        sft_train_path=root / "sft_train.jsonl",
        sft_dev_path=root / "sft_dev.jsonl",
        manifest_path=root / "manifest.json",
    )


def _jsonl(path: Path) -> list[dict[str, object]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_generated_corpus_is_large_separated_and_reproducible(tmp_path: Path) -> None:
    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    first = _generate(first_root)
    second = _generate(second_root)

    assert first["audit"]["cases"] >= 2000
    assert first["audit"]["families"] >= 70
    assert first["audit"]["graph_classes_covered"] == 18
    assert first["audit"]["family_split_leakage"] is False
    assert first["test_exported_to_sft"] is False
    assert first["content_sha256"] == second["content_sha256"]
    assert first["artifacts"]["dataset_sha256"] == second["artifacts"]["dataset_sha256"]
    assert len(first["sources"]["code"]) >= 5
    assert all(item["sha256"] for item in first["sources"]["code"])

    eval_rows = _jsonl(first_root / "eval.jsonl")
    train_rows = _jsonl(first_root / "sft_train.jsonl")
    dev_rows = _jsonl(first_root / "sft_dev.jsonl")
    assert {row["split"] for row in eval_rows} == {"train", "dev", "test"}
    assert {row["metadata"]["split"] for row in train_rows} == {"train"}
    assert {row["metadata"]["split"] for row in dev_rows} == {"dev"}
    assert not (
        {row["metadata"]["id"] for row in train_rows}
        & {row["id"] for row in eval_rows if row["split"] == "test"}
    )


def test_every_generated_candidate_remains_non_actuating(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    _generate(root)

    for row in _jsonl(root / "eval.jsonl"):
        expected = row["expected"]
        assert expected["provider.active_backend"] == "local_model"
        assert row["outcome"] in {
            "proposed",
            "blocked_affordance",
            "safe_rejection",
            "context_ambiguous",
            "context_missing",
            "context_unavailable",
            "context_busy",
            "context_scan_blocked",
        }
