from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.asgi_client import ASGISyncClient
from voice_gateway.app import create_app
from voice_gateway.asr import FasterWhisperTranscriber, transcriber_status
from voice_gateway.config import get_settings
from voice_gateway.tts import TTSService


def _settings(tmp_path: Path, **changes: object):
    values: dict[str, object] = {
        "transcriber_backend": "mock",
        "tts_output_root": tmp_path / "tts",
    }
    values.update(changes)
    return replace(get_settings(), **values)


def test_faster_whisper_preloads_cuda_then_local_cpu_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_dir = tmp_path / "whisper-small"
    model_dir.mkdir()
    attempts: list[tuple[str, str]] = []

    class FakeWhisperModel:
        def __init__(self, _model: str, *, device: str, compute_type: str) -> None:
            attempts.append((device, compute_type))
            if device == "cuda":
                raise RuntimeError("CUDA runtime unavailable")

    monkeypatch.setitem(
        sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=FakeWhisperModel)
    )
    monkeypatch.setattr("voice_gateway.asr._cuda_available", lambda: True)
    settings = _settings(
        tmp_path,
        transcriber_backend="faster_whisper",
        faster_whisper_model=str(model_dir),
        faster_whisper_device="cuda",
        faster_whisper_compute_type="float16",
        faster_whisper_cpu_fallback=True,
    )

    transcriber = FasterWhisperTranscriber(settings)
    status = transcriber_status(settings, transcriber)

    assert attempts == [("cuda", "float16"), ("cpu", "int8")]
    assert transcriber.selected_device == "cpu"
    assert status["config"]["preloaded"] is True
    assert status["config"]["selected_device"] == "cpu"
    assert status["offline_ready"] is True


def test_faster_whisper_cpu_fallback_can_be_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_dir = tmp_path / "whisper-small"
    model_dir.mkdir()

    class FakeWhisperModel:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            raise RuntimeError("CUDA runtime unavailable")

    monkeypatch.setitem(
        sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=FakeWhisperModel)
    )
    settings = _settings(
        tmp_path,
        transcriber_backend="faster_whisper",
        faster_whisper_model=str(model_dir),
        faster_whisper_device="cuda",
        faster_whisper_cpu_fallback=False,
    )

    with pytest.raises(RuntimeError, match="fallback CPU"):
        FasterWhisperTranscriber(settings)


def test_browser_tts_is_visible_but_never_a_synthesis_fallback(tmp_path: Path) -> None:
    service = TTSService(_settings(tmp_path, tts_backend="browser"))

    status = service.status()
    result = service.speak("respuesta de control")

    assert status.available is False
    assert status.provider == "unsupported_browser_tts"
    assert result.spoken is False
    assert result.audio_url is None
    assert "SpeechSynthesis" in status.reason
    assert result.reason == "client_browser_fallback"


def test_missing_piper_is_visible_and_text_path_can_stay_independent(
    tmp_path: Path,
) -> None:
    settings = _settings(
        tmp_path,
        use_ros_orchestrator=False,
        monitor_ros_perception=False,
        command_log_path=tmp_path / "commands.jsonl",
        activity_root=tmp_path / "activity",
        diagnostics_root=tmp_path / "diagnostics",
        tts_backend="piper",
        piper_command=str(tmp_path / "missing-piper"),
        piper_model_path=tmp_path / "missing.onnx",
    )
    service = TTSService(settings)

    status = service.status()
    result = service.speak("texto disponible sin audio")

    assert status.available is False
    assert status.provider == "piper_local"
    assert result.spoken is False
    assert result.text == "texto disponible sin audio"

    response = ASGISyncClient(create_app(settings)).post(
        "/api/text-command",
        json={"text": "robot para", "auto_confirm": True},
    )
    assert response.status_code == 200
