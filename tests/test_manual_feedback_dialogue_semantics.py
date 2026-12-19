from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from voice_gateway.semantic_interpreter import (
    LocalSemanticInterpreterError,
    SemanticInterpreter,
    normalize_contextual_asr_text,
)


SCHEMA = json.loads(
    (
        Path(__file__).resolve().parents[1]
        / "config/hri/semantic_interpreter_candidate.schema.json"
    ).read_text(encoding="utf-8")
)
CONTEXT = {
    "inventory": {
        "available": True,
        "objects": [
            {
                "object_id": "ball_orange_1",
                "class": "ball",
                "color": "orange",
                "affordances": ["approach", "take_snapshot", "push"],
                "motion_target_ready": True,
            },
            {
                "object_id": "bottle_green_1",
                "class": "bottle",
                "color": "green",
                "affordances": ["approach", "inspect", "take_snapshot"],
                "motion_target_ready": True,
            },
            {
                "object_id": "box_blue_1",
                "class": "box",
                "color": "blue",
                "affordances": ["approach", "inspect", "take_snapshot"],
                "motion_target_ready": True,
            },
            {
                "object_id": "button_red_1",
                "class": "button",
                "color": "red",
                "affordances": ["approach", "inspect", "press"],
                "motion_target_ready": True,
            },
        ],
    }
}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("vea la botella verde", "ve a la botella verde"),
        ("b a la botella verde", "ve a la botella verde"),
        ("v a la pelota laranja", "ve a la pelota naranja"),
        ("acercate a la pelota maranja", "acercate a la pelota naranja"),
    ],
)
def test_asr_repairs_are_bounded_by_live_context(raw: str, expected: str) -> None:
    assert normalize_contextual_asr_text(raw, CONTEXT) == expected


def test_asr_does_not_guess_without_matching_live_evidence() -> None:
    assert normalize_contextual_asr_text("vea la taza laranja", CONTEXT) == (
        "vea la taza laranja"
    )


def test_canonical_rule_command_never_calls_optional_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="configured-for-test",
        local_endpoint="http://127.0.0.1:8080/v1/chat/completions",
    )

    def forbidden(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise AssertionError("optional model called for canonical command")

    monkeypatch.setattr(interpreter, "_local_model_candidate", forbidden)
    monkeypatch.setattr(interpreter, "_cloud_gemini_candidate", forbidden)

    result = interpreter.interpret(
        "acercate a la botella verde",
        schema=SCHEMA,
        semantic_context=CONTEXT,
    )

    assert result.provider["active_backend"] == "rules"
    assert result.provider["local_model"]["attempted"] is False
    assert result.provider["cloud"]["attempted"] is False


@pytest.mark.parametrize(
    ("text", "intent", "action"),
    [
        ("acorta la distancia con el balon naranja", "approach_object", "approach"),
        ("aparta con un empuje suave el balon naranja", "push_object", "push"),
        ("inmortaliza el recipiente esmeralda", "take_snapshot", "take_snapshot"),
        ("coge la botella verde", "grasp_object", "grasp"),
        ("inspecciona el contenedor azul", "inspect_object", "inspect"),
        ("acciona una sola vez el boton rojo", "press_button", "press"),
        ("que puedes hacer ahora", "ask_capabilities", "report"),
        ("que estas haciendo", "report_status", "report"),
    ],
)
def test_reported_office_phrases_produce_valid_non_actuating_candidates(
    text: str,
    intent: str,
    action: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="configured-for-test",
        local_endpoint="http://127.0.0.1:8080/v1/chat/completions",
    )

    def forbidden(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise AssertionError("clear closed-graph phrase reached an optional model")

    monkeypatch.setattr(interpreter, "_local_model_candidate", forbidden)
    monkeypatch.setattr(interpreter, "_cloud_gemini_candidate", forbidden)

    result = interpreter.interpret(
        text,
        schema=SCHEMA,
        semantic_context=CONTEXT,
    )

    assert result.validation == {
        "schema_status": "ok",
        "policy_status": "ok",
        "errors": [],
    }
    assert result.candidate["intent"] == intent
    assert result.candidate["requested_action"] == action
    assert result.candidate["candidate_status"] == "proposed"
    assert result.candidate["safety"]["may_publish_ros"] is False
    assert result.candidate["safety"]["may_call_task_manager"] is False
    assert result.provider["active_backend"] == "rules"
    assert result.provider["local_model"]["attempted"] is False
    assert result.provider["cloud"]["attempted"] is False


@pytest.mark.parametrize(
    "text",
    [
        "robot para",
        "aborta y vuelve a la zona segura",
        "gira 90 grados",
        "vea la botella verde",
        "v a la pelota laranja",
    ],
)
def test_closed_or_deterministically_incomplete_phrases_never_call_models(
    text: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="configured-for-test",
        local_endpoint="http://127.0.0.1:8080/v1/chat/completions",
    )

    def forbidden(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise AssertionError("optional model called for a deterministic phrase")

    monkeypatch.setattr(interpreter, "_local_model_candidate", forbidden)
    monkeypatch.setattr(interpreter, "_cloud_gemini_candidate", forbidden)

    result = interpreter.interpret(
        text,
        schema=SCHEMA,
        semantic_context=CONTEXT,
    )

    assert result.provider["active_backend"] == "rules"
    assert result.provider["local_model"]["attempted"] is False
    assert result.provider["cloud"]["attempted"] is False


def test_unknown_uses_local_before_gemini_and_keeps_non_actuating_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="configured-for-test",
        local_endpoint="http://127.0.0.1:8080/v1/chat/completions",
    )
    local_candidate = interpreter._rules_candidate(
        "acercate a la botella verde",
        language="es",
    )
    local_candidate["source"] = "local_model"
    cloud_called = False

    monkeypatch.setattr(
        interpreter,
        "_local_model_candidate",
        lambda *_args, **_kwargs: copy.deepcopy(local_candidate),
    )

    def cloud(*_args: object, **_kwargs: object) -> dict[str, object]:
        nonlocal cloud_called
        cloud_called = True
        return {}

    monkeypatch.setattr(interpreter, "_cloud_gemini_candidate", cloud)
    result = interpreter.interpret(
        "quiero una aproximacion al recipiente esmeralda",
        schema=SCHEMA,
        semantic_context=CONTEXT,
    )

    assert result.provider["active_backend"] == "local_model"
    assert result.provider["local_model"]["attempted"] is True
    assert result.provider["cloud"]["attempted"] is False
    assert cloud_called is False
    assert result.candidate["safety"]["may_publish_ros"] is False
    assert result.candidate["safety"]["may_call_task_manager"] is False
    assert result.provider["may_publish_ros"] is False
    assert result.provider["may_call_task_manager"] is False


def test_local_failure_falls_through_to_gemini_only_for_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="configured-for-test",
        local_endpoint="http://127.0.0.1:8080/v1/chat/completions",
        cloud_min_interval_seconds=0.0,
    )
    cloud_candidate = interpreter._rules_candidate(
        "inspecciona la botella verde",
        language="es",
    )
    cloud_candidate["source"] = "api_model"
    monkeypatch.setattr(
        interpreter,
        "_local_model_candidate",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            LocalSemanticInterpreterError("local unavailable")
        ),
    )
    monkeypatch.setattr(
        interpreter,
        "_cloud_gemini_candidate",
        lambda *_args, **_kwargs: copy.deepcopy(cloud_candidate),
    )

    result = interpreter.interpret(
        "haz una observacion del recipiente esmeralda",
        schema=SCHEMA,
        semantic_context=CONTEXT,
    )

    assert result.provider["active_backend"] == "cloud_gemini"
    assert result.provider["local_model"]["attempted"] is True
    assert result.provider["cloud"]["attempted"] is True
    assert result.candidate["requested_action"] == "inspect"
    assert result.candidate["safety"]["may_publish_ros"] is False
