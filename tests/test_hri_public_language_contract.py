"""Keep the HRI graph's human-facing language free of implementation jargon."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from voice_gateway.app import _runtime_feedback_for_execution


GRAPH_PATH = (
    Path(__file__).resolve().parents[1]
    / "config"
    / "hri"
    / "proactive_assistant_graph.json"
)

PUBLIC_FIELDS = {
    "default_question",
    "expected_dialogue",
    "label",
    "prompt",
    "reason",
    "response",
    "start_phrase",
    "trigger_examples",
}

TECHNICAL_LANGUAGE = re.compile(
    r"(?:\bmock\b|\bD1\b|\bMoveIt\b|\breset\b|"
    r"parada\s+l[oó]gica|\bSafetySupervisor\b|\bgrafo\b|\bcontrato\b|"
    r"\btopics?\b|\b(?:ROS|Nav2|ArUco|TF)\b|\bID\b|"
    r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b)",
    re.IGNORECASE,
)


def _public_strings(
    value: Any, path: tuple[str | int, ...] = ()
) -> list[tuple[str, str]]:
    if isinstance(value, dict):
        strings: list[tuple[str, str]] = []
        for key, child in value.items():
            strings.extend(_public_strings(child, path + (key,)))
        return strings
    if isinstance(value, list):
        strings = []
        for index, child in enumerate(value):
            strings.extend(_public_strings(child, path + (index,)))
        return strings
    if isinstance(value, str) and path and path[-1] in PUBLIC_FIELDS:
        return [(".".join(map(str, path)), value)]
    return []


def test_public_hri_language_has_no_implementation_jargon() -> None:
    with GRAPH_PATH.open(encoding="utf-8") as stream:
        graph = json.load(stream)

    violations = [
        f"{path}: {text}"
        for path, text in _public_strings(graph)
        if TECHNICAL_LANGUAGE.search(text)
    ]

    assert (
        not violations
    ), "Technical language leaked into public HRI text:\n" + "\n".join(violations)


def test_runtime_acknowledgements_humanize_object_names_and_hide_jargon() -> None:
    payload = {
        "command": {
            "action": "push_object",
            "parameters": {
                "target_name": "ball_orange",
                "object_class": "ball",
            },
        },
        "outcome": {"executed": True},
    }

    text = str(_runtime_feedback_for_execution(payload)["initial_spoken_response"])

    assert "la pelota naranja" in text
    assert not TECHNICAL_LANGUAGE.search(text)
