"""Tests offline de la matriz de confusion de percepcion (observacion pura)."""

from __future__ import annotations

import pytest

from object_confusion import confusion_report


def test_perfect_predictions() -> None:
    pairs = [("persona", "persona"), ("caja", "caja"), ("persona", "persona")]
    r = confusion_report(pairs)
    assert r["accuracy"] == pytest.approx(1.0)
    assert r["per_class"]["persona"]["precision"] == pytest.approx(1.0)
    assert r["per_class"]["persona"]["recall"] == pytest.approx(1.0)


def test_known_confusion_counts() -> None:
    # 1 caja predicha como persona; 1 persona y 1 caja correctas.
    pairs = [("persona", "persona"), ("persona", "caja"), ("caja", "caja")]
    r = confusion_report(pairs)
    assert r["samples"] == 3
    assert r["accuracy"] == pytest.approx(2 / 3)
    assert r["matrix"]["caja"]["persona"] == 1  # real caja, predicho persona
    assert r["matrix"]["caja"]["caja"] == 1
    assert r["matrix"]["persona"]["persona"] == 1


def test_precision_recall_two_classes() -> None:
    # persona: tp=1, fp=1 (una caja predicha persona) -> precision 0.5, recall 1.0
    pairs = [("persona", "persona"), ("persona", "caja")]
    r = confusion_report(pairs)
    assert r["per_class"]["persona"]["precision"] == pytest.approx(0.5)
    assert r["per_class"]["persona"]["recall"] == pytest.approx(1.0)
    assert r["per_class"]["caja"]["recall"] == pytest.approx(0.0)


def test_empty_is_safe() -> None:
    r = confusion_report([])
    assert r["samples"] == 0
    assert r["accuracy"] == pytest.approx(0.0)
    assert r["labels"] == []
