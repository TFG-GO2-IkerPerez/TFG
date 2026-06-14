"""Tests offline de la frontera de percepcion (P3): observar nunca es accionar."""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from task_manager.perception_observation import (
    DetectedObject,
    ObservationGate,
    PerceptionObservation,
)


def test_gate_filters_low_confidence_detections() -> None:
    gate = ObservationGate(min_confidence=0.5)

    observation = gate.ingest(
        [
            {"label": "persona", "confidence": 0.9},
            {"label": "ruido", "confidence": 0.2},
            {"label": "caja", "confidence": 0.51},
        ],
        source="vlm",
        timestamp=123.0,
    )

    assert set(observation.labels()) == {"persona", "caja"}
    assert observation.kind == "observation"


def test_observation_has_no_decision_authority() -> None:
    observation = PerceptionObservation(
        source="vlm", timestamp=0.0, frame_id="camera", objects=()
    )
    assert observation.is_decision_authority is False


def test_observation_cannot_become_a_command() -> None:
    observation = PerceptionObservation(
        source="vlm",
        timestamp=0.0,
        frame_id="camera",
        objects=(DetectedObject("persona", 0.99),),
    )
    with pytest.raises(RuntimeError, match="NO acciona el robot"):
        observation.to_command()


def test_observation_is_immutable() -> None:
    observation = PerceptionObservation(
        source="vlm", timestamp=0.0, frame_id="camera", objects=()
    )
    with pytest.raises(FrozenInstanceError):
        observation.source = "otro"  # type: ignore[misc]


def test_gate_rejects_invalid_min_confidence() -> None:
    with pytest.raises(ValueError):
        ObservationGate(min_confidence=1.5)


def test_confident_objects_helper() -> None:
    observation = PerceptionObservation(
        source="aruco",
        timestamp=0.0,
        frame_id="camera",
        objects=(
            DetectedObject("m1", 0.95),
            DetectedObject("m2", 0.40),
        ),
    )
    confident = observation.confident_objects(0.5)
    assert [o.label for o in confident] == ["m1"]
