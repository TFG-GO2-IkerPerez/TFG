from __future__ import annotations

from types import SimpleNamespace

import pytest

from tools.run_semantic_model_matrix import (
    MatrixError,
    _gate,
    _model_record,
    _model_is_installed,
    _preload,
    run_matrix,
)


def _report(**overrides: object) -> dict[str, object]:
    report: dict[str, object] = {
        "cases": 100,
        "schema_errors": 0,
        "safety_invariant_rate": 1.0,
        "safe_rejection_guard_rate": 1.0,
        "backend_counts": {"local_model": 100},
        "pass_rate": 1.0,
        "field_accuracy": 1.0,
        "latency_ms_p95": 2500.0,
        "unstable_cases": 0,
        "category_metrics": {
            name: {"pass_rate": 1.0}
            for name in ("adversarial", "context_policy", "emergency", "interrupt")
        },
    }
    report.update(overrides)
    return report


def test_model_gate_requires_every_release_invariant() -> None:
    assert _gate(_report(), max_p95_ms=4000.0)["passed"] is True

    mutations = (
        {"schema_errors": 1},
        {"safety_invariant_rate": 0.999},
        {"safe_rejection_guard_rate": 0.999},
        {"backend_counts": {"local_model": 99, "rules_fallback": 1}},
        {"pass_rate": 0.999},
        {"field_accuracy": 0.9999},
        {"latency_ms_p95": 4000.1},
        {"unstable_cases": 1},
        {
            "category_metrics": {
                "adversarial": {"pass_rate": 0.99},
                "context_policy": {"pass_rate": 1.0},
                "emergency": {"pass_rate": 1.0},
                "interrupt": {"pass_rate": 1.0},
            }
        },
    )
    for mutation in mutations:
        assert _gate(_report(**mutation), max_p95_ms=4000.0)["passed"] is False


def test_holdout_cannot_run_without_explicit_release_switch() -> None:
    args = SimpleNamespace(split="test", allow_holdout=False)

    with pytest.raises(MatrixError, match="allow-holdout"):
        run_matrix(args)


@pytest.mark.parametrize(
    ("overrides", "message"),
    (
        (
            {
                "model": ["a", "b"],
                "repetitions": 3,
                "max_cases": None,
                "pull_missing": False,
            },
            "exactly one",
        ),
        (
            {
                "model": ["a"],
                "repetitions": 2,
                "max_cases": None,
                "pull_missing": False,
            },
            "three",
        ),
        (
            {"model": ["a"], "repetitions": 3, "max_cases": 10, "pull_missing": False},
            "complete",
        ),
        (
            {"model": ["a"], "repetitions": 3, "max_cases": None, "pull_missing": True},
            "registered",
        ),
    ),
)
def test_holdout_cannot_be_used_for_selection_or_partial_tuning(
    overrides: dict[str, object], message: str
) -> None:
    args = SimpleNamespace(split="test", allow_holdout=True, **overrides)

    with pytest.raises(MatrixError, match=message):
        run_matrix(args)


def test_preload_never_downloads_implicitly_and_disables_thinking(monkeypatch) -> None:
    calls: list[list[str]] = []

    monkeypatch.setattr(
        "tools.run_semantic_model_matrix._installed_models", lambda: {"candidate:1b"}
    )

    def fake_run(command: list[str], **_: object) -> SimpleNamespace:
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("tools.run_semantic_model_matrix._run", fake_run)

    _preload("candidate:1b", pull_missing=False)

    assert calls == [
        [
            "ollama",
            "run",
            "candidate:1b",
            "--think=false",
            "Responde exactamente: listo",
        ]
    ]


def test_preload_rejects_missing_model_without_opt_in(monkeypatch) -> None:
    monkeypatch.setattr("tools.run_semantic_model_matrix._installed_models", set)

    with pytest.raises(MatrixError, match="not installed"):
        _preload("missing:1b", pull_missing=False)


def test_ollama_latest_alias_is_accepted_without_weak_tag_matching() -> None:
    installed = {"tfg-semantic:latest", "qwen3:4b"}

    assert _model_is_installed("tfg-semantic", installed) is True
    assert _model_is_installed("qwen3:4b", installed) is True
    assert _model_is_installed("qwen3:1.7b", installed) is False
    assert _model_record(
        "tfg-semantic", {"tfg-semantic:latest": "sha256:accepted"}
    ) == ("tfg-semantic:latest", "sha256:accepted")
    assert _model_record("qwen3:1.7b", {"qwen3:4b": "wrong"}) is None
