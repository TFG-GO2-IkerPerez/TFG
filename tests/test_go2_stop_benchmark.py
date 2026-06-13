"""Tests offline del benchmark de parada (P2): FN=0 y latencia P95."""

from __future__ import annotations

import pytest

from stop_benchmark import evaluate_stop_events, extract_stop_events_from_audit


def test_all_stops_effected_under_threshold_pass() -> None:
    events = [
        {"requested_ts": 0.0, "effected_ts": 0.1},
        {"requested_ts": 1.0, "effected_ts": 1.2},
        {"requested_ts": 2.0, "effected_ts": 2.15},
    ]
    result = evaluate_stop_events(events, max_latency_s=0.5)
    assert result["false_negatives"] == 0
    assert result["passed"] is True
    assert result["p95_latency_s"] <= 0.5


def test_a_single_false_negative_fails() -> None:
    events = [
        {"requested_ts": 0.0, "effected_ts": 0.1},
        {"requested_ts": 1.0, "effected_ts": None},  # parada que no se efectuo.
    ]
    result = evaluate_stop_events(events, max_latency_s=0.5)
    assert result["false_negatives"] == 1
    assert result["passed"] is False


def test_negative_latency_counts_as_false_negative() -> None:
    events = [{"requested_ts": 5.0, "effected_ts": 4.0}]
    result = evaluate_stop_events(events)
    assert result["false_negatives"] == 1
    assert result["passed"] is False


def test_p95_latency_over_threshold_fails() -> None:
    events = [{"requested_ts": 0.0, "effected_ts": 0.9}]  # 0.9 s > 0.5 s.
    result = evaluate_stop_events(events, max_latency_s=0.5)
    assert result["false_negatives"] == 0
    assert result["passed"] is False
    assert result["p95_latency_s"] == pytest.approx(0.9)


def test_p95_computation_on_known_distribution() -> None:
    events = [
        {"requested_ts": 0.0, "effected_ts": lat}
        for lat in (0.1, 0.2, 0.3, 0.4, 0.5)
    ]
    result = evaluate_stop_events(events, max_latency_s=1.0)
    # P95 por interpolacion sobre [0.1..0.5] = 0.48.
    assert result["p95_latency_s"] == pytest.approx(0.48)
    assert result["max_latency_s"] == pytest.approx(0.5)


def test_empty_events_pass_vacuously() -> None:
    result = evaluate_stop_events([])
    assert result["false_negatives"] == 0
    assert result["passed"] is True
    assert result["samples"] == 0


def test_extract_stop_events_from_audit_records() -> None:
    records = [
        {
            "timestamp": "2026-06-13T10:00:00+00:00",
            "vendor_routing": {"is_stop": True},
        },
        {
            "timestamp": "2026-06-13T10:00:01+00:00",
            "vendor_routing": {"is_stop": False, "api_name": "Move"},
        },
        {"timestamp": "2026-06-13T10:00:02+00:00"},  # sin routing -> ignorado.
    ]
    events = extract_stop_events_from_audit(records)
    assert len(events) == 1
    assert events[0]["effected_ts"] is None
    assert events[0]["requested_ts"] is not None
