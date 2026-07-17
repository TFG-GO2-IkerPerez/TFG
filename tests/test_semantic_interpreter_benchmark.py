"""Tests del benchmark offline del SemanticInterpreter. Sin red ni modelos."""

from __future__ import annotations

import json
import hashlib
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pytest

import benchmark_semantic_interpreters as benchmark_module
from benchmark_semantic_interpreters import (
    BenchmarkInputError,
    DEFAULT_CONTEXT_PATH,
    DEFAULT_CONTEXTS_PATH,
    DEFAULT_DATASET_PATH,
    SemanticInterpreter,
    benchmark_interpreter,
    build_interpreter,
    build_parser,
    build_guarded_activation_evidence,
    default_cases,
    load_cases,
    load_context_profiles,
    load_schema,
    load_semantic_context,
    main,
    percentile,
    guarded_activation_preflight,
    _require_guarded_activation_arguments,
    _guarded_input_snapshot,
    _validate_guarded_input_snapshot,
)


class _FixedLatencyClock:
    def __init__(self, step: float) -> None:
        self.now = 0.0
        self.step = step

    def __call__(self) -> float:
        value = self.now
        self.now += self.step
        return value


def _measured_payload() -> dict[str, object]:
    return {
        "schema": "tfg.semantic-interpreter.benchmark.v1",
        "ok": True,
        "cases": 1,
        "passed_cases": 1,
        "failures": [],
    }


def test_percentile_interpolates() -> None:
    values = [10.0, 20.0, 30.0, 40.0]
    assert percentile(values, 0) == 10.0
    assert percentile(values, 50) == 25.0
    assert percentile(values, 95) == 38.5
    assert percentile([5.0], 95) == 5.0


def test_default_benchmark_passes_rules_contract() -> None:
    result = benchmark_interpreter(
        SemanticInterpreter(),
        default_cases(),
        schema=load_schema(),
        clock=_FixedLatencyClock(0.002),
    )
    payload = result.to_dict()
    assert payload["schema"] == "tfg.semantic-interpreter.benchmark.v1"
    assert payload["ok"] is True
    assert payload["configured_backend"] == "rules"
    assert payload["active_backend"] == "rules"
    assert payload["backend_counts"] == {"rules": payload["cases"]}
    assert payload["context"]["inventory_available"] is False
    assert payload["cases"] >= 20
    assert payload["passed_cases"] == payload["cases"]
    assert payload["schema_errors"] == 0
    assert payload["evaluated_case_ids"] == sorted(
        case.case_id for case in default_cases()
    )
    assert payload["field_accuracy"] == 1.0
    assert payload["field_metrics"]["intent"]["accuracy"] == 1.0
    assert payload["confusion_matrices"]["intent"]
    assert payload["confusion_matrices"]["requested_action"]
    assert payload["safety_invariant_rate"] == 1.0
    assert payload["safe_rejection_guard_rate"] == 1.0
    assert payload["latency_ms_p50"] == 2.0
    assert payload["latency_ms_p95"] == 2.0
    assert payload["failures"] == []


def test_benchmark_reports_monotonic_progress() -> None:
    events: list[tuple[int, int, str]] = []
    cases = default_cases()[:2]

    benchmark_interpreter(
        SemanticInterpreter(),
        cases,
        schema=load_schema(),
        repetitions=2,
        progress_callback=lambda completed, total, case: events.append(
            (completed, total, case.case_id)
        ),
    )

    assert [completed for completed, _, _ in events] == [1, 2, 3, 4]
    assert {total for _, total, _ in events} == {4}
    assert [case_id for _, _, case_id in events] == [
        cases[0].case_id,
        cases[1].case_id,
        cases[0].case_id,
        cases[1].case_id,
    ]


def test_default_dataset_is_versioned_local_corpus() -> None:
    cases = default_cases()
    case_ids = {case.case_id for case in cases}

    assert DEFAULT_DATASET_PATH.is_file()
    assert "approach_first_blue_ball" in case_ids
    assert "safe_zone_direct_navigation" in case_ids
    assert "return_home_origin" in case_ids
    assert "charging_station_natural" in case_ids
    assert "unsupported_direct_turn" in case_ids


def test_model_benchmark_corpus_stays_small_and_contextual() -> None:
    path = DEFAULT_DATASET_PATH.with_name(
        "semantic_interpreter_model_benchmark_es.jsonl"
    )
    cases = load_cases(path)

    assert [case.case_id for case in cases] == [
        "indirect_photo_requires_escalation",
        "indirect_photo_local_anchor",
    ]
    assert all("object.object_id" in case.expected for case in cases)


def test_default_context_uses_real_graph_and_exposes_no_geometry() -> None:
    context = load_semantic_context()
    serialized = json.dumps(context, ensure_ascii=False)

    assert DEFAULT_CONTEXT_PATH.is_file()
    assert context["catalog"]["graph_version"] == "2026.07.proactive-assistant-graph-v4"
    assert context["inventory"]["available"] is True
    assert context["inventory"]["validated_object_count"] == 6
    assert context["inventory"]["objects"][0]["object_id"] == "ball_blue_1"
    for forbidden in ("x_m", "y_m", "distance_m", "bearing_deg", "approach_goal"):
        assert forbidden not in serialized


def test_large_model_eval_corpus_has_held_out_splits_and_context_profiles() -> None:
    path = DEFAULT_DATASET_PATH.with_name("semantic_interpreter_model_eval_es.jsonl")
    cases = load_cases(path)
    split_counts = Counter(case.split for case in cases)
    categories = {case.category for case in cases}
    profiles = load_context_profiles(
        DEFAULT_CONTEXTS_PATH,
        default_context=load_semantic_context(),
    )

    assert len(cases) >= 70
    assert split_counts["train"] >= 25
    assert split_counts["dev"] >= 10
    assert split_counts["test"] >= 20
    assert {
        "photo",
        "inspection",
        "approach",
        "environment",
        "contact",
        "ambiguity",
        "runtime_policy",
        "adversarial",
    }.issubset(categories)
    assert {
        "default",
        "ambiguous_blue_ball",
        "missing_bottle",
        "empty_inventory",
        "inventory_unavailable",
        "busy",
        "scan_blocked",
    }.issubset(profiles)
    assert len(profiles["ambiguous_blue_ball"]["inventory"]["objects"]) == 7
    assert profiles["busy"]["runtime"]["busy"] is True


def test_benchmark_reports_fallback_backend_without_model_download() -> None:
    result = benchmark_interpreter(
        SemanticInterpreter(configured_backend="local_model"),
        default_cases()[-1:],
        schema=load_schema(),
        clock=_FixedLatencyClock(0.001),
    )
    payload = result.to_dict()
    assert payload["ok"] is True
    assert payload["configured_backend"] == "local_model"
    assert payload["active_backend"] == "rules_fallback"
    assert payload["backend_counts"] == {"rules_fallback": 1}


def test_dataset_loader_accepts_local_json_and_jsonl(tmp_path: Path) -> None:
    json_path = tmp_path / "cases.json"
    jsonl_path = tmp_path / "cases.jsonl"
    row = {
        "id": "custom",
        "text": "ayuda",
        "expected": {"intent": "ask_capabilities"},
    }
    json_path.write_text(json.dumps({"cases": [row]}), encoding="utf-8")
    jsonl_path.write_text(json.dumps(row) + "\n", encoding="utf-8")

    assert load_cases(json_path)[0].case_id == "custom"
    assert load_cases(jsonl_path)[0].expected["intent"] == "ask_capabilities"


def test_dataset_loader_rejects_remote_paths() -> None:
    try:
        load_cases(Path("https://example.invalid/cases.jsonl"))
    except BenchmarkInputError as exc:
        assert "local JSON or JSONL" in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("remote dataset path was accepted")


def test_cli_writes_json_report(tmp_path: Path) -> None:
    output = tmp_path / "semantic-benchmark.json"

    exit_code = main(["--backend", "rules", "--output", str(output)])

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert exit_code == 0
    assert payload["ok"] is True
    assert payload["schema"] == "tfg.semantic-interpreter.benchmark.v1"
    assert payload["active_backend"] == "rules"
    assert payload["context"] == {
        "version": "tfg.hri.semantic-context.v1",
        "graph_version": "2026.07.proactive-assistant-graph-v4",
        "inventory_available": True,
        "validated_object_count": 6,
        "truncated": False,
    }


def test_cli_filters_repeated_case_ids_after_split(tmp_path: Path) -> None:
    dataset = tmp_path / "cases.jsonl"
    output = tmp_path / "selected.json"
    rows = (
        {
            "id": "dev_one",
            "text": "estado",
            "split": "dev",
            "expected": {"requested_action": "report"},
        },
        {
            "id": "dev_two",
            "text": "para",
            "split": "dev",
            "expected": {"requested_action": "stop"},
        },
        {
            "id": "test_one",
            "text": "estado",
            "split": "test",
            "expected": {"requested_action": "report"},
        },
    )
    dataset.write_text(
        "".join(json.dumps(row) + "\n" for row in rows),
        encoding="utf-8",
    )

    exit_code = main(
        [
            "--backend",
            "rules",
            "--dataset",
            str(dataset),
            "--split",
            "dev",
            "--case-id",
            "dev_two",
            "--output",
            str(output),
        ]
    )

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert exit_code == 0
    assert payload["cases"] == 1
    assert payload["split_counts"] == {"dev": 1}


def test_cli_rejects_case_id_outside_selected_split(tmp_path: Path, capsys) -> None:
    dataset = tmp_path / "cases.jsonl"
    dataset.write_text(
        json.dumps(
            {
                "id": "test_only",
                "text": "estado",
                "split": "test",
                "expected": {"requested_action": "report"},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    exit_code = main(
        [
            "--dataset",
            str(dataset),
            "--split",
            "test",
            "--case-id",
            "missing",
        ]
    )

    assert exit_code == 2
    err = json.loads(capsys.readouterr().err)
    assert "dataset has no selected cases after split: missing" in err["error"]


def test_cli_reports_bad_dataset_without_traceback(capsys) -> None:
    exit_code = main(["--dataset", "/tmp/missing-semantic-cases.jsonl"])

    assert exit_code == 2
    err = json.loads(capsys.readouterr().err)
    assert err["ok"] is False
    assert err["schema"] == "tfg.semantic-interpreter.benchmark.v1"


def test_guarded_activation_evidence_binds_local_artifact_and_inputs(
    tmp_path: Path,
) -> None:
    dataset = tmp_path / "regression.jsonl"
    schema = tmp_path / "schema.json"
    context = tmp_path / "context.json"
    contexts = tmp_path / "contexts.json"
    registration = tmp_path / "registration.json"
    model = tmp_path / "candidate.gguf"
    model.write_bytes(b"candidate-model")
    model_sha256 = hashlib.sha256(model.read_bytes()).hexdigest()
    for path in (dataset, schema, context, contexts):
        path.write_text('{"fixture": true}\n', encoding="utf-8")
    registration.write_text(
        json.dumps(
            {
                "schema": "tfg.semantic_local_model_prepare.v2",
                "ok": True,
                "registration_executed": True,
                "model_name": "candidate:latest",
                "model_path": str(model),
                "model_sha256": model_sha256,
                "ollama_model_name": "candidate:latest",
                "ollama_model_id": "sha256:candidate",
                "endpoint": "http://127.0.0.1:11434/api/chat",
                "keep_alive": "30m",
                "execution_boundary": {
                    "may_publish_ros": False,
                    "may_call_task_manager": False,
                    "may_generate_motion_command": False,
                },
            }
        ),
        encoding="utf-8",
    )
    provider = {
        "local_model": {"model": "candidate:latest"},
        "may_publish_ros": False,
        "may_call_task_manager": False,
    }

    evidence = build_guarded_activation_evidence(
        model_name="candidate:latest",
        registration_report=registration,
        dataset=dataset,
        schema=schema,
        context=context,
        contexts=contexts,
        provider=provider,
        git={"commit": "clean-commit", "dirty": False},
        installed_records={"candidate:latest": "sha256:candidate"},
        measured_payload=_measured_payload(),
        now=lambda: datetime(2026, 7, 14, 12, 0, tzinfo=timezone.utc),
    )

    assert evidence["source_git"] == {"commit": "clean-commit", "dirty": False}
    assert evidence["model"] == "candidate:latest"
    assert evidence["ollama_model_name"] == "candidate:latest"
    assert evidence["ollama_model_id"] == "sha256:candidate"
    assert evidence["endpoint"] == "http://127.0.0.1:11434/api/chat"
    assert evidence["inputs"]["dataset"]["path"] == str(dataset.resolve())
    assert len(evidence["inputs"]["dataset"]["sha256"]) == 64
    assert len(evidence["measured_payload_sha256"]) == 64
    assert evidence["execution_boundary"]["may_publish_ros"] is False
    assert evidence["execution_boundary"]["may_call_task_manager"] is False


def test_guarded_activation_evidence_rejects_wrong_model_or_dirty_git(
    tmp_path: Path,
) -> None:
    fixture = tmp_path / "fixture.json"
    fixture.write_text("{}\n", encoding="utf-8")
    registration = tmp_path / "registration.json"
    registration.write_text(
        json.dumps(
            {
                "schema": "tfg.semantic_local_model_prepare.v2",
                "ok": True,
                "registration_executed": True,
                "model_name": "candidate:latest",
                "model_path": str(fixture),
                "model_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
                "ollama_model_id": "sha256:candidate",
                "endpoint": "http://127.0.0.1:11434/api/chat",
                "execution_boundary": {
                    "may_publish_ros": False,
                    "may_call_task_manager": False,
                    "may_generate_motion_command": False,
                },
            }
        ),
        encoding="utf-8",
    )
    provider = {
        "local_model": {"model": "other:latest"},
        "may_publish_ros": False,
        "may_call_task_manager": False,
    }

    with pytest.raises(BenchmarkInputError, match="does not match"):
        build_guarded_activation_evidence(
            model_name="candidate:latest",
            registration_report=registration,
            dataset=fixture,
            schema=fixture,
            context=fixture,
            contexts=fixture,
            provider=provider,
            git={"commit": "clean-commit", "dirty": False},
            installed_records={"candidate:latest": "sha256:candidate"},
            measured_payload=_measured_payload(),
        )
    provider["local_model"] = {"model": "candidate:latest"}
    with pytest.raises(BenchmarkInputError, match="clean Git"):
        build_guarded_activation_evidence(
            model_name="candidate:latest",
            registration_report=registration,
            dataset=fixture,
            schema=fixture,
            context=fixture,
            contexts=fixture,
            provider=provider,
            git={"commit": "clean-commit", "dirty": True},
            installed_records={"candidate:latest": "sha256:candidate"},
            measured_payload=_measured_payload(),
        )


def test_guarded_activation_evidence_resolves_registered_latest_alias(
    tmp_path: Path,
) -> None:
    fixture = tmp_path / "fixture.json"
    fixture.write_text("{}\n", encoding="utf-8")
    registration = tmp_path / "registration.json"
    registration.write_text(
        json.dumps(
            {
                "schema": "tfg.semantic_local_model_prepare.v2",
                "ok": True,
                "registration_executed": True,
                "model_name": "candidate",
                "model_path": str(fixture),
                "model_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
                "ollama_model_name": "candidate:latest",
                "ollama_model_id": "sha256:candidate",
                "endpoint": "http://127.0.0.1:11434/api/chat",
                "execution_boundary": {
                    "may_publish_ros": False,
                    "may_call_task_manager": False,
                    "may_generate_motion_command": False,
                },
            }
        ),
        encoding="utf-8",
    )
    provider = {
        "local_model": {"model": "candidate"},
        "may_publish_ros": False,
        "may_call_task_manager": False,
    }

    evidence = build_guarded_activation_evidence(
        model_name="candidate",
        registration_report=registration,
        dataset=fixture,
        schema=fixture,
        context=fixture,
        contexts=fixture,
        provider=provider,
        git={"commit": "clean-commit", "dirty": False},
        installed_records={"candidate:latest": "sha256:candidate"},
        measured_payload=_measured_payload(),
    )

    assert evidence["ollama_model_name"] == "candidate:latest"
    with pytest.raises(BenchmarkInputError, match="differs from registration"):
        build_guarded_activation_evidence(
            model_name="candidate",
            registration_report=registration,
            dataset=fixture,
            schema=fixture,
            context=fixture,
            contexts=fixture,
            provider=provider,
            git={"commit": "clean-commit", "dirty": False},
            installed_records={"candidate:latest": "sha256:other"},
            measured_payload=_measured_payload(),
        )


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--repetitions", "2"], "at least three repetitions"),
        (["--max-cases", "1"], "complete dataset without filters"),
        (["--case-id", "one"], "complete dataset without filters"),
        (["--split", "test"], "complete dataset with --split all"),
    ],
)
def test_guarded_preflight_rejects_partial_evaluation_before_ollama(
    extra: list[str], message: str
) -> None:
    args = build_parser().parse_args(
        [
            "--backend",
            "local_model",
            "--live-models",
            "--force-model",
            "--guarded-activation-evidence",
            "--model-name",
            "candidate",
            "--registration-report",
            "registration.json",
            "--dataset",
            "regression.jsonl",
            "--contexts",
            "contexts.json",
            "--repetitions",
            "3",
            *extra,
        ]
    )

    with pytest.raises(BenchmarkInputError, match=message):
        _require_guarded_activation_arguments(args)


def test_guarded_preflight_builds_registered_local_only_candidate(
    tmp_path: Path,
) -> None:
    model = tmp_path / "candidate.gguf"
    model.write_bytes(b"candidate")
    registration = tmp_path / "registration.json"
    registration.write_text(
        json.dumps(
            {
                "schema": "tfg.semantic_local_model_prepare.v2",
                "ok": True,
                "registration_executed": True,
                "model_name": "candidate",
                "model_path": str(model),
                "model_sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
                "ollama_model_name": "candidate:latest",
                "ollama_model_id": "sha256:candidate",
                "endpoint": "http://127.0.0.1:11434/api/chat",
                "keep_alive": "30m",
                "execution_boundary": {
                    "may_publish_ros": False,
                    "may_call_task_manager": False,
                    "may_generate_motion_command": False,
                },
            }
        ),
        encoding="utf-8",
    )
    dataset = tmp_path / "regression.jsonl"
    dataset.write_text(
        json.dumps({"id": "one", "text": "para", "expected": {}}) + "\n",
        encoding="utf-8",
    )
    contexts = tmp_path / "contexts.json"
    contexts.write_text('{"profiles": {}}\n', encoding="utf-8")
    args = build_parser().parse_args(
        [
            "--backend",
            "local_model",
            "--live-models",
            "--force-model",
            "--guarded-activation-evidence",
            "--model-name",
            "candidate",
            "--registration-report",
            str(registration),
            "--dataset",
            str(dataset),
            "--contexts",
            str(contexts),
            "--repetitions",
            "3",
        ]
    )
    preflight = guarded_activation_preflight(
        args,
        cases=load_cases(dataset),
        git={"commit": "clean", "dirty": False},
        installed_records={"candidate:latest": "sha256:candidate"},
    )

    interpreter = build_interpreter(
        backend="local_model", live_models=True, guarded_preflight=preflight
    )
    status = interpreter.status()
    assert status["configured_backend"] == "local_model"
    assert status["local_model"]["model"] == "candidate"
    assert status["cloud"]["configured"] is False
    assert status["cloud"]["api_key_configured"] is False
    assert status["may_publish_ros"] is False
    assert status["may_call_task_manager"] is False
    assert preflight.inputs["dataset"]["path"] == str(dataset.resolve())
    assert preflight.inputs["contexts"]["path"] == str(contexts.resolve())

    with pytest.raises(BenchmarkInputError, match="differs from registration"):
        guarded_activation_preflight(
            args,
            cases=load_cases(dataset),
            git={"commit": "clean", "dirty": False},
            installed_records={"candidate:latest": "sha256:tampered"},
        )


@pytest.mark.parametrize(
    "changed_input",
    ("dataset", "schema", "context", "contexts", "benchmark_tool"),
)
def test_guarded_preflight_rejects_any_input_changed_before_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    changed_input: str,
) -> None:
    model = tmp_path / "candidate.gguf"
    model.write_bytes(b"candidate")
    registration = tmp_path / "registration.json"
    registration.write_text(
        json.dumps(
            {
                "schema": "tfg.semantic_local_model_prepare.v2",
                "ok": True,
                "registration_executed": True,
                "model_name": "candidate",
                "model_path": str(model),
                "model_sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
                "ollama_model_name": "candidate:latest",
                "ollama_model_id": "sha256:candidate",
                "endpoint": "http://127.0.0.1:11434/api/chat",
                "execution_boundary": {
                    "may_publish_ros": False,
                    "may_call_task_manager": False,
                    "may_generate_motion_command": False,
                },
            }
        ),
        encoding="utf-8",
    )
    inputs = {
        "dataset": tmp_path / "regression.jsonl",
        "schema": tmp_path / "schema.json",
        "context": tmp_path / "context.json",
        "contexts": tmp_path / "contexts.json",
        "benchmark_tool": tmp_path / "benchmark_tool.py",
    }
    inputs["dataset"].write_text(
        json.dumps({"id": "one", "text": "para", "expected": {}}) + "\n",
        encoding="utf-8",
    )
    for key in ("schema", "context", "contexts"):
        inputs[key].write_text("{}\n", encoding="utf-8")
    inputs["benchmark_tool"].write_text("# benchmark\n", encoding="utf-8")
    monkeypatch.setattr(benchmark_module, "__file__", str(inputs["benchmark_tool"]))
    args = build_parser().parse_args(
        [
            "--backend",
            "local_model",
            "--live-models",
            "--force-model",
            "--guarded-activation-evidence",
            "--model-name",
            "candidate",
            "--registration-report",
            str(registration),
            "--dataset",
            str(inputs["dataset"]),
            "--schema",
            str(inputs["schema"]),
            "--context",
            str(inputs["context"]),
            "--contexts",
            str(inputs["contexts"]),
            "--repetitions",
            "3",
        ]
    )
    preflight = guarded_activation_preflight(
        args,
        cases=load_cases(inputs["dataset"]),
        git={"commit": "clean", "dirty": False},
        installed_records={"candidate:latest": "sha256:candidate"},
    )

    inputs[changed_input].write_text("changed\n", encoding="utf-8")

    with pytest.raises(BenchmarkInputError, match="changed after preflight"):
        _validate_guarded_input_snapshot(preflight.inputs)


def test_guarded_preflight_rejects_input_changed_after_initial_snapshot(
    tmp_path: Path,
) -> None:
    model = tmp_path / "candidate.gguf"
    model.write_bytes(b"candidate")
    registration = tmp_path / "registration.json"
    registration.write_text(
        json.dumps(
            {
                "schema": "tfg.semantic_local_model_prepare.v2",
                "ok": True,
                "registration_executed": True,
                "model_name": "candidate",
                "model_path": str(model),
                "model_sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
                "ollama_model_name": "candidate:latest",
                "ollama_model_id": "sha256:candidate",
                "endpoint": "http://127.0.0.1:11434/api/chat",
                "execution_boundary": {
                    "may_publish_ros": False,
                    "may_call_task_manager": False,
                    "may_generate_motion_command": False,
                },
            }
        ),
        encoding="utf-8",
    )
    dataset = tmp_path / "regression.jsonl"
    dataset.write_text(
        json.dumps({"id": "one", "text": "para", "expected": {}}) + "\n",
        encoding="utf-8",
    )
    schema = tmp_path / "schema.json"
    context = tmp_path / "context.json"
    contexts = tmp_path / "contexts.json"
    for path in (schema, context, contexts):
        path.write_text("{}\n", encoding="utf-8")
    args = build_parser().parse_args(
        [
            "--backend",
            "local_model",
            "--live-models",
            "--force-model",
            "--guarded-activation-evidence",
            "--model-name",
            "candidate",
            "--registration-report",
            str(registration),
            "--dataset",
            str(dataset),
            "--schema",
            str(schema),
            "--context",
            str(context),
            "--contexts",
            str(contexts),
            "--repetitions",
            "3",
        ]
    )
    snapshot = _guarded_input_snapshot(
        dataset=dataset,
        schema=schema,
        context=context,
        contexts=contexts,
    )
    cases = load_cases(dataset)
    dataset.write_text("changed\n", encoding="utf-8")

    with pytest.raises(BenchmarkInputError, match="changed after preflight"):
        guarded_activation_preflight(
            args,
            cases=cases,
            git={"commit": "clean", "dirty": False},
            installed_records={"candidate:latest": "sha256:candidate"},
            input_snapshot=snapshot,
        )
