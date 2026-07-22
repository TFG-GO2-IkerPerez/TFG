from __future__ import annotations

import json

from voice_gateway.semantic_interpreter import SemanticInterpreter


class _Response:
    def __init__(self, payload: dict[str, object]) -> None:
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return json.dumps(self._payload).encode("utf-8")


def test_readiness_reports_loaded_local_model_without_cloud_request(
    monkeypatch,
) -> None:
    requested: list[str] = []

    def fake_urlopen(request, timeout):
        requested.append(str(request))
        assert timeout <= 1.0
        return _Response({"models": [{"model": "semantic-model:latest"}]})

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="configured-secret",
        local_endpoint="http://127.0.0.1:11434/api/chat",
        local_model="semantic-model",
        local_format="ollama_chat",
    )

    readiness = interpreter.probe_readiness(cache_seconds=0)

    assert readiness["recovery_order"] == ["rules", "local_model", "cloud_gemini"]
    assert readiness["effective_optional_recovery"] == "local_model"
    assert readiness["local_model"]["ready"] is True
    assert readiness["cloud"]["live_probe_performed"] is False
    assert requested == ["http://127.0.0.1:11434/api/ps"]


def test_readiness_does_not_accept_an_unconfigured_local_model_tag(
    monkeypatch,
) -> None:
    def fake_urlopen(*_args, **_kwargs):
        return _Response({"models": [{"name": "semantic-model:experiment"}]})

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="configured-secret",
        local_endpoint="http://127.0.0.1:11434/api/chat",
        local_model="semantic-model",
        local_format="ollama_chat",
    )

    readiness = interpreter.probe_readiness(cache_seconds=0)

    assert readiness["local_model"]["loaded_models"] == ["semantic-model:experiment"]
    assert readiness["local_model"]["ready"] is False
    assert readiness["effective_optional_recovery"] == "cloud_gemini"


def test_readiness_supports_preloaded_openai_compatible_local_model(
    monkeypatch,
) -> None:
    requested: list[str] = []

    def fake_urlopen(request, timeout):
        requested.append(str(request))
        assert timeout <= 1.0
        return _Response({"object": "list", "data": [{"id": "semantic-model"}]})

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="configured-secret",
        local_endpoint="http://127.0.0.1:8080/v1/chat/completions",
        local_model="semantic-model",
        local_format="openai_chat",
    )

    readiness = interpreter.probe_readiness(cache_seconds=0)

    assert requested == ["http://127.0.0.1:8080/v1/models"]
    assert readiness["local_model"]["readiness_endpoint"] == requested[0]
    assert readiness["local_model"]["loaded_models"] == ["semantic-model"]
    assert readiness["local_model"]["ready"] is True
    assert readiness["effective_optional_recovery"] == "local_model"
    assert readiness["cloud"]["live_probe_performed"] is False


def test_readiness_falls_through_to_cloud_without_marking_offline_unusable(
    monkeypatch,
) -> None:
    def unavailable(*_args, **_kwargs):
        raise OSError("offline")

    monkeypatch.setattr("urllib.request.urlopen", unavailable)
    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="configured-secret",
        local_endpoint="http://127.0.0.1:11434/api/chat",
        local_model="semantic-model",
        local_format="ollama_chat",
    )

    readiness = interpreter.probe_readiness(cache_seconds=0)

    assert readiness["ready"] is True
    assert readiness["offline_usable"] is True
    assert readiness["local_model"]["ready"] is False
    assert readiness["effective_optional_recovery"] == "cloud_gemini"


def test_interpretation_provider_reports_measured_latency() -> None:
    result = SemanticInterpreter(configured_backend="rules").interpret(
        "inmortaliza el recipiente esmeralda"
    )

    assert isinstance(result.provider["latency_ms"], float)
    assert result.provider["latency_ms"] >= 0.0
