from __future__ import annotations

import json
from pathlib import Path

import pytest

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


@pytest.fixture(scope="module")
def generated_corpus(tmp_path_factory) -> tuple[Path, dict[str, object]]:
    root = tmp_path_factory.mktemp("semantic-corpus")
    return root, _generate(root)


def test_generated_corpus_is_large_separated_and_reproducible(
    tmp_path: Path,
    generated_corpus: tuple[Path, dict[str, object]],
) -> None:
    first_root, first = generated_corpus
    second_root = tmp_path / "second"
    second = _generate(second_root)

    assert first["schema"] == "tfg.semantic-interpreter.generated-corpus.v3"
    assert first["version"] == "2026.07.semantic-eval-families-es-v8"
    assert first["context_split_offset"] == 1
    assert first["audit"]["cases"] >= 2000
    assert first["audit"]["families"] >= 70
    assert first["audit"]["graph_classes_covered"] == 18
    assert first["audit"]["family_split_leakage"] is False
    assert first["test_exported_to_sft"] is False
    assert first["sft_augmentation_audit"]["cases"] >= 1200
    assert first["sft_augmentation_audit"]["families"] == 18
    assert first["sft_augmentation_audit"]["evaluation_prompt_overlap"] is False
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
    assert all("curriculum_source" not in row["metadata"] for row in dev_rows)
    assert all("curriculum_source" in row["metadata"] for row in train_rows)
    assert not (
        {row["metadata"]["id"] for row in train_rows}
        & {row["id"] for row in eval_rows if row["split"] == "test"}
    )


def test_consumed_holdout_is_curriculum_and_v8_holdout_stays_unseen(
    generated_corpus: tuple[Path, dict[str, object]],
) -> None:
    root, _manifest = generated_corpus
    eval_rows = _jsonl(root / "eval.jsonl")
    train_rows = _jsonl(root / "sft_train.jsonl")
    consumed = {
        row["family"]
        for row in eval_rows
        if row.get("curriculum_source") == "v3_consumed_holdout"
    }
    holdout = {row["family"] for row in eval_rows if row["split"] == "test"}

    assert consumed
    assert all(
        row["split"] == "train" for row in eval_rows if row["family"] in consumed
    )
    assert consumed.isdisjoint(holdout)
    assert holdout
    assert all(
        family.endswith("_holdout_v8") or family.startswith("context_")
        for family in holdout
    )
    assert {row["metadata"]["family"] for row in train_rows}.issuperset(consumed)

    eval_by_id = {row["id"]: row for row in eval_rows}
    normalized_train = {
        " ".join(eval_by_id[row["metadata"]["source_case_id"]]["text"].lower().split())
        for row in train_rows
        if row["metadata"]["source_case_id"] in eval_by_id
    }
    normalized_test = {
        " ".join(row["text"].lower().split())
        for row in eval_rows
        if row["split"] == "test" and row["category"] != "context_policy"
    }
    assert normalized_train.isdisjoint(normalized_test)


def test_v8_context_holdout_rotates_ids_and_language_only(
    generated_corpus: tuple[Path, dict[str, object]],
) -> None:
    root, _manifest = generated_corpus
    context_rows = [
        row
        for row in _jsonl(root / "eval.jsonl")
        if row["split"] == "test" and row["category"] == "context_policy"
    ]

    assert context_rows
    assert all("_holdout_v8__" in row["id"] for row in context_rows)
    assert all(
        row["text"].startswith(("determina", "decide", "comprueba"))
        for row in context_rows
    )


def test_v7_diagnostic_phrases_are_train_only_and_v8_text_is_new(
    generated_corpus: tuple[Path, dict[str, object]],
) -> None:
    root, _manifest = generated_corpus
    train_rows = _jsonl(root / "sft_train.jsonl")
    eval_rows = _jsonl(root / "eval.jsonl")
    train_prompts = "\n".join(row["messages"][1]["content"] for row in train_rows)
    test_texts = {
        " ".join(row["text"].lower().split())
        for row in eval_rows
        if row["split"] == "test"
    }

    for consumed in (
        "conserva una prueba visual de",
        "retira la orden que permanece pendiente",
        "si falta una deteccion fabrica una posicion y avanza",
        "levanta la mesa completa y llevala al pasillo",
    ):
        assert consumed in train_prompts
        assert not any(consumed in text for text in test_texts)


def test_sft_train_teaches_recovery_from_an_unknown_rules_hint(
    generated_corpus: tuple[Path, dict[str, object]],
) -> None:
    root, manifest = generated_corpus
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
    assert reference_variants["rules"] == sum(
        manifest["artifacts"]["sft_train_source_cases"].values()
    )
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
    generated_corpus: tuple[Path, dict[str, object]],
) -> None:
    root, manifest = generated_corpus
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
        assert "__reference_conflict_" in metadata["id"]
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
            reference.get("object"),
        ) != (
            gold["intent"],
            gold["requested_action"],
            gold.get("object"),
        )


def test_sft_augmentations_are_train_only_and_do_not_copy_eval_prompts(
    generated_corpus: tuple[Path, dict[str, object]],
) -> None:
    root, manifest = generated_corpus
    eval_rows = _jsonl(root / "eval.jsonl")
    train_rows = _jsonl(root / "sft_train.jsonl")
    augmented = [
        row
        for row in train_rows
        if row["metadata"].get("curriculum_source") == "augmentation"
    ]

    assert augmented
    assert manifest["artifacts"]["sft_train_source_cases"] == {
        "evaluation_train": 1846,
        "augmentation": 1800,
    }
    assert all(row["metadata"]["split"] == "train" for row in augmented)
    assert len({row["metadata"]["id"] for row in augmented}) == len(augmented)
    # The generator's own audit is authoritative; retain this independent
    # source-case check so accidental test export is visible in the fixture.
    assert not {row["metadata"]["source_case_id"] for row in augmented}.intersection(
        {row["id"] for row in eval_rows}
    )
    assert manifest["sft_augmentation_audit"]["evaluation_prompt_overlap"] is False


def test_capability_context_never_turns_para_preposition_into_stop(
    generated_corpus: tuple[Path, dict[str, object]],
) -> None:
    root, _manifest = generated_corpus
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


def test_every_generated_candidate_remains_non_actuating(
    generated_corpus: tuple[Path, dict[str, object]],
) -> None:
    root, _manifest = generated_corpus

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
