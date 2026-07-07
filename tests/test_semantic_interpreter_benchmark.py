"""Tests del benchmark offline del SemanticInterpreter. Sin red ni modelos."""

from __future__ import annotations

import json
from pathlib import Path

from benchmark_semantic_interpreters import (
    BenchmarkInputError,
    DEFAULT_DATASET_PATH,
    SemanticInterpreter,
    benchmark_interpreter,
    default_cases,
    load_cases,
    load_schema,
    main,
    percentile,
)


class _FixedLatencyClock:
    def __init__(self, step: float) -> None:
        self.now = 0.0
        self.step = step

    def __call__(self) -> float:
        value = self.now
        self.now += self.step
        return value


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
    assert payload["cases"] >= 20
    assert payload["passed_cases"] == payload["cases"]
    assert payload["schema_errors"] == 0
    assert payload["field_accuracy"] == 1.0
    assert payload["latency_ms_p50"] == 2.0
    assert payload["latency_ms_p95"] == 2.0
    assert payload["failures"] == []


def test_default_dataset_is_versioned_local_corpus() -> None:
    cases = default_cases()
    case_ids = {case.case_id for case in cases}

    assert DEFAULT_DATASET_PATH.is_file()
    assert "approach_first_blue_ball" in case_ids
    assert "safe_zone_direct_navigation" in case_ids
    assert "return_home_origin" in case_ids
    assert "charging_station_natural" in case_ids
    assert "unsupported_direct_turn" in case_ids


def test_benchmark_reports_fallback_backend_without_model_download() -> None:
    result = benchmark_interpreter(
        SemanticInterpreter(configured_backend="local_model"),
        default_cases()[:1],
        schema=load_schema(),
        clock=_FixedLatencyClock(0.001),
    )
    payload = result.to_dict()
    assert payload["ok"] is True
    assert payload["configured_backend"] == "local_model"
    assert payload["active_backend"] == "rules_fallback"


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


def test_cli_reports_bad_dataset_without_traceback(capsys) -> None:
    exit_code = main(["--dataset", "/tmp/missing-semantic-cases.jsonl"])

    assert exit_code == 2
    err = json.loads(capsys.readouterr().err)
    assert err["ok"] is False
    assert err["schema"] == "tfg.semantic-interpreter.benchmark.v1"
