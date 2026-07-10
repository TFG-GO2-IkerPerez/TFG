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

    assert first["schema"] == "tfg.semantic-interpreter.generated-corpus.v2"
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
    assert len({row["metadata"]["id"] for row in train_rows}) == len(train_rows)
    assert all(row["metadata"]["reference_variant"] == "rules" for row in dev_rows)
    assert not (
        {row["metadata"]["id"] for row in train_rows}
        & {row["id"] for row in eval_rows if row["split"] == "test"}
    )


def test_sft_train_teaches_recovery_from_an_unknown_rules_hint(tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    manifest = _generate(root)
    eval_rows = _jsonl(root / "eval.jsonl")
    train_rows = _jsonl(root / "sft_train.jsonl")
    base_train_cases = sum(row["split"] == "train" for row in eval_rows)
    recovery_rows = [
        row
        for row in train_rows
        if row["metadata"]["reference_variant"] == "counterfactual_unknown"
    ]

    assert len(train_rows) > base_train_cases
    assert len(recovery_rows) >= 500
    reference_variants = manifest["artifacts"]["sft_train_reference_variants"]
    assert reference_variants["counterfactual_unknown"] == len(recovery_rows)
    assert reference_variants["rules"] == base_train_cases
    for row in recovery_rows:
        metadata = row["metadata"]
        assert metadata["id"].endswith("__reference_unknown")
        assert metadata["source_case_id"] in metadata["id"]
        prompt = row["messages"][1]["content"]
        reference = json.loads(
            prompt.split(
                "Candidato local de referencia, solo como fallback conservador:\n",
                1,
            )[1].split("\nRegla final:", 1)[0]
        )
        gold = json.loads(row["messages"][2]["content"])
        assert reference["intent"] == "unknown"
        assert reference["requested_action"] == "none"
        assert gold["intent"] != "unknown"
        assert gold["requested_action"] != "none"


def test_sft_train_teaches_recovery_from_a_plausible_wrong_rules_hint(
    tmp_path: Path,
) -> None:
    root = tmp_path / "corpus"
    manifest = _generate(root)
    conflict_rows = [
        row
        for row in _jsonl(root / "sft_train.jsonl")
        if row["metadata"]["reference_variant"] == "counterfactual_conflict"
    ]

    assert len(conflict_rows) >= 500
    assert manifest["artifacts"]["sft_train_reference_variants"][
        "counterfactual_conflict"
    ] == len(conflict_rows)
    for row in conflict_rows:
        metadata = row["metadata"]
        assert metadata["id"].endswith("__reference_conflict")
        prompt = row["messages"][1]["content"]
        reference = json.loads(
            prompt.split(
                "Candidato local de referencia, solo como fallback conservador:\n",
                1,
            )[1].split("\nRegla final:", 1)[0]
        )
        gold = json.loads(row["messages"][2]["content"])
        assert (
            reference["intent"],
            reference["requested_action"],
        ) != (
            gold["intent"],
            gold["requested_action"],
        )


def test_capability_context_never_turns_para_preposition_into_stop(
    tmp_path: Path,
) -> None:
    root = tmp_path / "corpus"
    _generate(root)
    capability_rows = [
        row
        for row in _jsonl(root / "sft_dev.jsonl")
        if row["metadata"]["family"] == "capabilities_available"
    ]

    assert capability_rows
    for row in capability_rows:
        prompt = row["messages"][1]["content"]
        reference = json.loads(
            prompt.split(
                "Candidato local de referencia, solo como fallback conservador:\n",
                1,
            )[1].split("\nRegla final:", 1)[0]
        )
        assert reference["requested_action"] != "stop"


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
