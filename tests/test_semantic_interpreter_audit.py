from __future__ import annotations

import copy
import io
import json
import urllib.error
from pathlib import Path
from typing import Any

import pytest

import voice_gateway.semantic_interpreter as semantic_module
from voice_gateway.semantic_interpreter import (
    SemanticInterpreter,
    build_local_model_request_body,
    validate_candidate_contract,
)


SCHEMA = json.loads(
    (
        Path(__file__).resolve().parents[1]
        / "config"
        / "hri"
        / "semantic_interpreter_candidate.schema.json"
    ).read_text(encoding="utf-8")
)
REPO_ROOT = Path(__file__).resolve().parents[1]


def test_jsonschema_runtime_dependency_is_declared_for_all_install_paths() -> None:
    requirements = (REPO_ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    setup_py = (REPO_ROOT / "ros2_ws/src/apps/voice_gateway/setup.py").read_text(
        encoding="utf-8"
    )
    package_xml = (REPO_ROOT / "ros2_ws/src/apps/voice_gateway/package.xml").read_text(
        encoding="utf-8"
    )

    assert "jsonschema>=4.18,<5.0" in requirements
    assert '"jsonschema>=4.18,<5.0"' in setup_py
    assert "<exec_depend>python3-jsonschema</exec_depend>" in package_xml


def test_safety_supervisor_is_a_direct_voice_gateway_dependency() -> None:
    setup_py = (REPO_ROOT / "ros2_ws/src/apps/voice_gateway/setup.py").read_text(
        encoding="utf-8"
    )
    package_xml = (REPO_ROOT / "ros2_ws/src/apps/voice_gateway/package.xml").read_text(
        encoding="utf-8"
    )

    assert '"safety_supervisor"' in setup_py
    assert "<exec_depend>safety_supervisor</exec_depend>" in package_xml


def _rules_candidate(text: str, *, source: str) -> dict[str, Any]:
    candidate = SemanticInterpreter()._rules_candidate(text, language="es")
    candidate["source"] = source
    return candidate


@pytest.mark.parametrize(
    ("keep_alive", "expected"),
    [("-1", -1), ("0", 0), ("30s", "30s")],
)
def test_ollama_keep_alive_preserves_numeric_json_type(
    keep_alive: str,
    expected: int | str,
) -> None:
    payload = build_local_model_request_body(
        "ollama_chat",
        model="qwen3:4b",
        prompt="interpreta sin ejecutar",
        schema={"type": "object"},
        keep_alive=keep_alive,
    )

    serialized = json.loads(json.dumps(payload))

    assert serialized["keep_alive"] == expected
    assert type(serialized["keep_alive"]) is type(expected)


def test_ollama_invalid_keep_alive_is_omitted() -> None:
    payload = build_local_model_request_body(
        "ollama_chat",
        model="qwen3:4b",
        prompt="interpreta sin ejecutar",
        schema={"type": "object"},
        keep_alive="forever",
    )

    assert "keep_alive" not in payload


@pytest.mark.parametrize(
    ("mutate", "expected_error"),
    [
        (
            lambda candidate: candidate["object"].update({"invented": True}),
            "schema:object:additionalProperties",
        ),
        (
            lambda candidate: candidate["constraints"].update({"needs_motion": "yes"}),
            "schema:constraints.needs_motion:type",
        ),
        (
            lambda candidate: candidate.update({"requires_confirmation": "false"}),
            "schema:requires_confirmation:type",
        ),
    ],
)
def test_published_schema_rejects_nested_extras_and_wrong_types(
    mutate: Any,
    expected_error: str,
) -> None:
    candidate = _rules_candidate("aproximate a la pelota azul", source="api_model")
    mutate(candidate)

    validation = validate_candidate_contract(candidate, SCHEMA)

    assert validation["schema_status"] == "error"
    assert expected_error in validation["errors"]


def test_invalid_local_candidate_fails_closed_to_safe_rules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    interpreter = SemanticInterpreter(
        configured_backend="local_model",
        local_endpoint="http://127.0.0.1:8080/v1/chat/completions",
    )
    invalid = _rules_candidate("robot estado", source="local_model")
    invalid["requires_confirmation"] = "false"
    monkeypatch.setattr(
        interpreter,
        "_local_model_candidate",
        lambda *_args, **_kwargs: copy.deepcopy(invalid),
    )

    result = interpreter.interpret(
        "robot estado", schema=SCHEMA, force_optional_model=True
    )

    assert result.candidate["source"] == "deterministic_rules"
    assert result.validation["schema_status"] == "ok"
    assert result.provider["active_backend"] == "rules_fallback"
    assert "local_candidate_schema_error" in result.provider["fallback"]
    assert result.candidate["safety"]["may_publish_ros"] is False
    assert result.candidate["safety"]["may_call_task_manager"] is False


def test_missing_schema_validator_keeps_rules_safe_and_blocks_model_candidates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rules = _rules_candidate("robot estado", source="deterministic_rules")
    model = copy.deepcopy(rules)
    model["source"] = "local_model"
    monkeypatch.setattr(semantic_module, "Draft202012Validator", None)

    rules_validation = validate_candidate_contract(rules, SCHEMA)
    model_validation = validate_candidate_contract(model, SCHEMA)

    assert rules_validation["schema_status"] == "ok"
    assert model_validation["schema_status"] == "error"
    assert "schema_validator_unavailable" in model_validation["errors"]


def test_gemini_key_is_never_sent_to_an_untrusted_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="private-test-key",
        gemini_endpoint="https://example.invalid/v1/interactions",
        local_first_before_cloud=False,
    )
    monkeypatch.setattr(
        semantic_module.urllib.request,
        "urlopen",
        lambda *_args, **_kwargs: pytest.fail("untrusted endpoint must not be called"),
    )

    result = interpreter.interpret(
        "haz una foto de la pelota azul",
        schema=SCHEMA,
        force_optional_model=True,
    )

    assert result.provider["active_backend"] == "rules_fallback"
    assert result.provider["cloud"]["endpoint_allowed"] is False
    assert "official HTTPS host" in result.provider["fallback"]
    assert result.candidate["source"] == "deterministic_rules"


def test_local_semantic_clarification_can_escalate_once_to_cloud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="test-key",
        gemini_models=("gemini-test",),
        local_endpoint="http://127.0.0.1:8080/v1/chat/completions",
        local_first_before_cloud=True,
    )
    local = _rules_candidate("aproximate al objeto", source="local_model")
    cloud = _rules_candidate("aproximate a la pelota azul", source="api_model")
    calls = {"cloud": 0}
    monkeypatch.setattr(
        interpreter,
        "_local_model_candidate",
        lambda *_args, **_kwargs: copy.deepcopy(local),
    )

    def _cloud_candidate(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        calls["cloud"] += 1
        return copy.deepcopy(cloud)

    monkeypatch.setattr(interpreter, "_cloud_gemini_candidate", _cloud_candidate)

    result = interpreter.interpret("aproximate al objeto", schema=SCHEMA)

    assert calls["cloud"] == 1
    assert result.provider["active_backend"] == "cloud_gemini"
    assert result.provider["local_model"]["attempted"] is True
    assert result.provider["cloud"]["attempted"] is True
    assert result.candidate["source"] == "api_model"
    canonical = result.candidate["reparse_hint"]["canonical_text"]
    assert canonical
    reparsed = interpreter.parser.parse(canonical, source="audit_test")
    assert reparsed.action.value == "find_visual_target"
    assert result.candidate["safety"]["may_publish_ros"] is False


def test_accepted_local_action_does_not_spend_cloud_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="test-key",
        gemini_models=("gemini-test",),
        local_endpoint="http://127.0.0.1:8080/v1/chat/completions",
        local_first_before_cloud=True,
    )
    local = _rules_candidate("robot estado", source="local_model")
    monkeypatch.setattr(
        interpreter,
        "_local_model_candidate",
        lambda *_args, **_kwargs: copy.deepcopy(local),
    )
    monkeypatch.setattr(
        interpreter,
        "_cloud_gemini_candidate",
        lambda *_args, **_kwargs: pytest.fail("cloud must not be called"),
    )

    result = interpreter.interpret(
        "robot estado", schema=SCHEMA, force_optional_model=True
    )

    assert result.provider["active_backend"] == "local_model"
    assert result.provider["cloud"]["attempted"] is False
    budget = result.provider["cloud"]["per_utterance_budget"]
    assert budget["requests_used"] == 0
    assert result.candidate["source"] == "local_model"


def test_cloud_budget_caps_requests_per_utterance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, float]] = []

    def _failing_urlopen(request: Any, timeout: float) -> object:
        body = json.loads(request.data.decode("utf-8"))
        calls.append((body["model"], timeout))
        raise urllib.error.HTTPError(
            request.full_url,
            503,
            "Service Unavailable",
            {},
            io.BytesIO(b'{"error":{"status":"UNAVAILABLE"}}'),
        )

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _failing_urlopen,
    )
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        timeout_seconds=3.0,
        gemini_api_key="test-key",
        gemini_model="gemini-a",
        gemini_models=("gemini-a", "gemini-b"),
        gemini_endpoint=(
            "https://generativelanguage.googleapis.com/v1beta/interactions"
        ),
        cloud_max_requests_per_utterance=2,
        cloud_total_timeout_seconds=5.0,
        cloud_min_interval_seconds=0.0,
        local_first_before_cloud=False,
    )

    result = interpreter.interpret("haz una comprobacion rara", schema=SCHEMA)

    assert [model for model, _timeout in calls] == ["gemini-a", "gemini-b"]
    assert all(0 < timeout <= 3.0 for _model, timeout in calls)
    budget = result.provider["cloud"]["per_utterance_budget"]
    assert budget["source"] == "semantic_interpreter_per_utterance"
    assert budget["requests_used"] == 2
    assert budget["max_requests"] == 2
    assert budget["exhausted"] is True
    assert budget["exhausted_reason"] == "max_requests"
    assert result.candidate["source"] == "deterministic_rules"


def test_cloud_budget_reduces_timeout_to_remaining_wall_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [100.0]
    calls: list[float] = []

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.time.monotonic",
        lambda: clock[0],
    )

    def _slow_failure(_request: object, timeout: float) -> object:
        calls.append(timeout)
        clock[0] += timeout
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _slow_failure,
    )
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        timeout_seconds=3.0,
        gemini_api_key="test-key",
        gemini_models=("gemini-a", "gemini-b"),
        gemini_endpoint=(
            "https://generativelanguage.googleapis.com/v1beta/interactions"
        ),
        cloud_max_requests_per_utterance=4,
        cloud_total_timeout_seconds=5.0,
        cloud_min_interval_seconds=0.0,
        local_first_before_cloud=False,
    )

    result = interpreter.interpret("haz una comprobacion rara", schema=SCHEMA)

    assert calls == pytest.approx([3.0, 2.0])
    budget = result.provider["cloud"]["per_utterance_budget"]
    assert budget["requests_used"] == 2
    assert budget["total_timeout_seconds"] == 5.0
    assert budget["exhausted_reason"] == "total_timeout"


@pytest.mark.parametrize(
    ("http_status", "expected_backoff_reason"),
    [(429, "rate_limited"), (503, "unavailable")],
)
def test_cloud_min_interval_is_global_across_gemini_models(
    monkeypatch: pytest.MonkeyPatch,
    http_status: int,
    expected_backoff_reason: str,
) -> None:
    clock = [100.0]
    calls: list[str] = []

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.time.monotonic",
        lambda: clock[0],
    )

    class _FakeResponse:
        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            candidate = _rules_candidate("robot estado", source="api_model")
            return json.dumps(
                {
                    "candidates": [
                        {"content": {"parts": [{"text": json.dumps(candidate)}]}}
                    ]
                }
            ).encode("utf-8")

    def _urlopen(request: Any, timeout: float) -> object:
        assert 0 < timeout <= 3.0
        body = json.loads(request.data.decode("utf-8"))
        model = str(body["model"])
        calls.append(model)
        if model == "gemini-a":
            raise urllib.error.HTTPError(
                request.full_url,
                http_status,
                "Provider rejected request",
                {},
                io.BytesIO(b'{"error":{"status":"PROVIDER_ERROR"}}'),
            )
        return _FakeResponse()

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _urlopen,
    )
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="test-key",
        gemini_model="gemini-a",
        gemini_models=("gemini-a", "gemini-b"),
        gemini_endpoint=(
            "https://generativelanguage.googleapis.com/v1beta/interactions"
        ),
        cloud_min_interval_seconds=12.0,
        cloud_max_requests_per_utterance=2,
        local_first_before_cloud=False,
    )

    first = interpreter.interpret(
        "haz una comprobacion rara", schema=SCHEMA, force_optional_model=True
    )

    assert calls == ["gemini-a"]
    assert first.provider["active_backend"] == "rules_fallback"
    assert first.provider["cloud"]["per_utterance_budget"]["requests_used"] == 1
    assert first.provider["cloud"]["cooldown_active"] is True
    assert first.provider["cloud"]["cooldown_scope"] == "global"
    assert first.provider["cloud"]["cooldown_models"]["gemini-a"]["reason"] == (
        "rate_limit_guard"
    )
    assert first.provider["cloud"]["backoff_models"]["gemini-a"]["reason"] == (
        expected_backoff_reason
    )

    clock[0] += 12.0
    second = interpreter.interpret(
        "robot estado", schema=SCHEMA, force_optional_model=True
    )

    assert calls == ["gemini-a", "gemini-b"]
    assert second.provider["active_backend"] == "cloud_gemini"
    assert second.provider["cloud"]["attempted"] is True
    assert second.candidate["source"] == "api_model"


@pytest.mark.parametrize(
    ("text", "action"),
    [
        ("robot, para", "stop"),
        ("cancela la tarea", "cancel"),
        ("emergencia", "emergency_abort_to_safe_zone"),
    ],
)
def test_critical_commands_never_reach_optional_models_even_when_forced(
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    action: str,
) -> None:
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="test-key",
        local_endpoint="http://127.0.0.1:8080/v1/chat/completions",
    )
    monkeypatch.setattr(
        interpreter,
        "_local_model_candidate",
        lambda *_args, **_kwargs: pytest.fail("critical command reached local model"),
    )
    monkeypatch.setattr(
        interpreter,
        "_cloud_gemini_candidate",
        lambda *_args, **_kwargs: pytest.fail("critical command reached cloud"),
    )

    result = interpreter.interpret(text, schema=SCHEMA, force_optional_model=True)

    assert result.candidate["requested_action"] == action
    assert result.provider["active_backend"] == "rules"
    assert result.provider["local_model"]["attempted"] is False
    assert result.provider["cloud"]["attempted"] is False


def test_cloud_timeout_is_bounded_and_remote_error_does_not_expose_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_timeouts: list[float] = []

    def _failing_urlopen(request: Any, timeout: float) -> object:
        seen_timeouts.append(timeout)
        raise urllib.error.HTTPError(
            request.full_url,
            500,
            "Internal Server Error",
            {},
            io.BytesIO(b'{"error":"test-key-must-not-leak"}'),
        )

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen",
        _failing_urlopen,
    )
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        timeout_seconds=30.0,
        gemini_api_key="test-key-must-not-leak",
        gemini_models=("gemini-test",),
        gemini_endpoint=(
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-test:generateContent"
        ),
        cloud_max_requests_per_utterance=1,
        local_first_before_cloud=False,
    )

    result = interpreter.interpret("blorpea", schema=SCHEMA)

    assert seen_timeouts == [3.0]
    assert result.provider["cloud"]["request_timeout_seconds"] == 3.0
    assert "test-key-must-not-leak" not in result.provider["fallback"]
    assert result.candidate["intent"] == "unknown"
    assert result.candidate["candidate_status"] == "needs_clarification"
