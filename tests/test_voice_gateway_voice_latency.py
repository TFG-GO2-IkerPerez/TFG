from __future__ import annotations

import asyncio
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

pytest.importorskip("fastapi")

import voice_gateway.app as gateway_app  # noqa: E402
from voice_gateway.asr import (  # noqa: E402
    TranscriptionCancelled,
    TranscriptionResult,
    _run_cancellable_command,
)
from voice_gateway.config import get_settings  # noqa: E402
from voice_gateway.tts import TTSCancelled, TTSService  # noqa: E402


class BlockingTranscriber:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.cancelled = threading.Event()

    def transcribe(
        self,
        _audio_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        mock_transcript: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> TranscriptionResult:
        del filename, mime_type, mock_transcript
        self.started.set()
        deadline = time.monotonic() + 2.0
        while cancel_event is None or not cancel_event.wait(0.005):
            if time.monotonic() >= deadline:
                raise RuntimeError("test backend was not cancelled")
        self.cancelled.set()
        raise TranscriptionCancelled("blocked ASR cancelled")


def _settings(tmp_path: Path, **changes: object):
    values: dict[str, object] = {
        "transcriber_backend": "mock",
        "asr_timeout_seconds": 2.0,
        "use_ros_orchestrator": False,
        "monitor_ros_perception": False,
        "command_log_path": tmp_path / "mock_hw" / "command_log.jsonl",
        "activity_root": tmp_path / "voice_gateway_activity",
        "diagnostics_root": tmp_path / "diagnostics",
        "tts_backend": "disabled",
    }
    values.update(changes)
    return replace(get_settings(), **values)


async def _wait_until_set(event: threading.Event, timeout: float = 0.75) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not event.is_set():
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError("blocking backend did not start")
        await asyncio.sleep(0.001)


@pytest.mark.parametrize("priority_path", ["emergency", "text_stop"])
def test_priority_stop_latency_stays_below_250ms_with_blocked_asr(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    priority_path: str,
) -> None:
    backend = BlockingTranscriber()
    monkeypatch.setattr(gateway_app, "build_transcriber", lambda _settings: backend)
    app = gateway_app.create_app(_settings(tmp_path))

    async def exercise() -> tuple[float, httpx.Response, httpx.Response]:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            audio_task = asyncio.create_task(
                client.post(
                    "/api/audio-preview",
                    files={"audio": ("sample.webm", b"blocked", "audio/webm")},
                )
            )
            await _wait_until_set(backend.started)
            started_at = time.perf_counter()
            if priority_path == "emergency":
                priority_response = await asyncio.wait_for(
                    client.post("/api/emergency-stop"), timeout=0.25
                )
            else:
                priority_response = await asyncio.wait_for(
                    client.post(
                        "/api/text-command",
                        json={"text": "robot para", "auto_confirm": True},
                    ),
                    timeout=0.25,
                )
            elapsed = time.perf_counter() - started_at
            audio_response = await asyncio.wait_for(audio_task, timeout=0.5)
            return elapsed, priority_response, audio_response

    elapsed, priority_response, audio_response = asyncio.run(exercise())

    assert priority_response.status_code == 200
    assert elapsed <= 0.25
    assert backend.cancelled.wait(0.25)
    assert audio_response.status_code == 409
    assert audio_response.json()["detail"]["code"] == "transcriber_cancelled"


def test_emergency_stop_cancels_blocked_tts_below_250ms(tmp_path: Path) -> None:
    app = gateway_app.create_app(_settings(tmp_path))
    started = threading.Event()
    cancelled = threading.Event()

    def blocking_speak(
        _text: str, *, cancel_event: threading.Event | None = None
    ) -> None:
        started.set()
        deadline = time.monotonic() + 2.0
        while cancel_event is None or not cancel_event.wait(0.005):
            if time.monotonic() >= deadline:
                raise RuntimeError("test TTS backend was not cancelled")
        cancelled.set()
        raise TTSCancelled("blocked TTS cancelled")

    app.state.tts_service.speak = blocking_speak

    async def exercise() -> tuple[float, httpx.Response, httpx.Response]:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            tts_task = asyncio.create_task(
                client.post("/api/tts/speak", json={"text": "mensaje bloqueado"})
            )
            await _wait_until_set(started)
            started_at = time.perf_counter()
            stop_response = await asyncio.wait_for(
                client.post("/api/emergency-stop"), timeout=0.25
            )
            elapsed = time.perf_counter() - started_at
            tts_response = await asyncio.wait_for(tts_task, timeout=0.5)
            return elapsed, stop_response, tts_response

    elapsed, stop_response, tts_response = asyncio.run(exercise())

    assert stop_response.status_code == 200
    assert elapsed <= 0.25
    assert cancelled.wait(0.25)
    assert tts_response.status_code == 409
    assert tts_response.json()["detail"]["code"] == "voice_work_cancelled"


def test_tts_is_rejected_while_asr_owns_half_duplex_channel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = BlockingTranscriber()
    monkeypatch.setattr(gateway_app, "build_transcriber", lambda _settings: backend)
    app = gateway_app.create_app(_settings(tmp_path))

    async def exercise() -> tuple[httpx.Response, httpx.Response]:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            audio_task = asyncio.create_task(
                client.post(
                    "/api/audio-preview",
                    files={"audio": ("sample.webm", b"blocked", "audio/webm")},
                )
            )
            await _wait_until_set(backend.started)
            tts_response = await client.post(
                "/api/tts/speak", json={"text": "no debe solaparse"}
            )
            await client.post("/api/emergency-stop")
            audio_response = await asyncio.wait_for(audio_task, timeout=0.5)
            return tts_response, audio_response

    tts_response, audio_response = asyncio.run(exercise())

    assert tts_response.status_code == 409
    assert tts_response.json()["detail"]["code"] == "half_duplex_busy"
    assert audio_response.status_code == 409


def test_asr_timeout_is_bounded_and_requests_cooperative_cancellation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = BlockingTranscriber()
    monkeypatch.setattr(gateway_app, "build_transcriber", lambda _settings: backend)
    app = gateway_app.create_app(_settings(tmp_path, asr_timeout_seconds=0.25))

    async def exercise() -> tuple[float, httpx.Response]:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            started_at = time.perf_counter()
            response = await client.post(
                "/api/audio-preview",
                files={"audio": ("sample.webm", b"blocked", "audio/webm")},
            )
            return time.perf_counter() - started_at, response

    elapsed, response = asyncio.run(exercise())

    assert response.status_code == 504
    assert response.json()["detail"]["code"] == "transcriber_timeout"
    assert elapsed < 0.6
    assert backend.cancelled.wait(0.25)


def test_cancelled_client_request_signals_asr_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = BlockingTranscriber()
    monkeypatch.setattr(gateway_app, "build_transcriber", lambda _settings: backend)
    app = gateway_app.create_app(_settings(tmp_path))

    async def exercise() -> None:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            audio_task = asyncio.create_task(
                client.post(
                    "/api/audio-preview",
                    files={"audio": ("sample.webm", b"blocked", "audio/webm")},
                )
            )
            await _wait_until_set(backend.started)
            audio_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await audio_task

    asyncio.run(exercise())

    assert backend.cancelled.wait(0.25)


def test_piper_process_is_terminated_on_cancellation(tmp_path: Path) -> None:
    fake_piper = tmp_path / "fake_piper.py"
    marker = tmp_path / "fake_piper.started"
    fake_piper.write_text(
        """from pathlib import Path
import argparse
import time

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument('--output_file')
args, _unknown = parser.parse_known_args()
Path(__file__).with_suffix('.started').write_text('started', encoding='utf-8')
time.sleep(5)
Path(args.output_file).write_bytes(b'RIFF')
""",
        encoding="utf-8",
    )
    model = tmp_path / "voice.onnx"
    model.write_bytes(b"test-model")
    settings = _settings(
        tmp_path,
        tts_backend="piper",
        tts_output_root=tmp_path / "tts",
        piper_command=f"{sys.executable} {fake_piper}",
        piper_model_path=model,
        piper_timeout_seconds=2.0,
    )
    service = TTSService(settings)
    cancel_event = threading.Event()
    errors: list[Exception] = []

    def synthesize() -> None:
        try:
            service.speak("mensaje de prueba", cancel_event=cancel_event)
        except Exception as exc:
            errors.append(exc)

    worker = threading.Thread(target=synthesize, daemon=True)
    worker.start()
    deadline = time.monotonic() + 1.0
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.005)
    assert marker.exists()

    started_at = time.perf_counter()
    cancel_event.set()
    worker.join(timeout=0.5)
    elapsed = time.perf_counter() - started_at

    assert not worker.is_alive()
    assert elapsed < 0.5
    assert len(errors) == 1
    assert isinstance(errors[0], TTSCancelled)
    assert list(service.output_root.glob("*.wav")) == []


def test_asr_preprocessing_process_is_terminated_on_cancellation(
    tmp_path: Path,
) -> None:
    blocker = tmp_path / "block_asr_process.py"
    marker = tmp_path / "block_asr_process.started"
    blocker.write_text(
        """from pathlib import Path
import time

Path(__file__).with_suffix('.started').write_text('started', encoding='utf-8')
time.sleep(5)
""",
        encoding="utf-8",
    )
    cancel_event = threading.Event()
    errors: list[Exception] = []

    def preprocess() -> None:
        try:
            _run_cancellable_command(
                [sys.executable, str(blocker)],
                timeout_seconds=2.0,
                cancel_event=cancel_event,
            )
        except Exception as exc:
            errors.append(exc)

    worker = threading.Thread(target=preprocess, daemon=True)
    worker.start()
    deadline = time.monotonic() + 1.0
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.005)
    assert marker.exists()

    started_at = time.perf_counter()
    cancel_event.set()
    worker.join(timeout=0.5)
    elapsed = time.perf_counter() - started_at

    assert not worker.is_alive()
    assert elapsed < 0.5
    assert len(errors) == 1
    assert isinstance(errors[0], TranscriptionCancelled)


def test_voice_timeouts_are_clamped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VOICE_GATEWAY_ASR_TIMEOUT_SECONDS", "0")
    monkeypatch.setenv("VOICE_GATEWAY_PIPER_TIMEOUT_SECONDS", "999")

    settings = get_settings()

    assert settings.asr_timeout_seconds == 0.25
    assert settings.piper_timeout_seconds == 120.0


def test_demo_uses_one_cancellation_policy_for_asr_tts_and_priority_stop() -> None:
    demo_js = (
        Path(__file__).resolve().parents[1]
        / "ros2_ws/src/apps/voice_gateway/voice_gateway/static/demo.js"
    ).read_text(encoding="utf-8")
    audio_preview = demo_js.split("async function previewAudio(blob) {", 1)[1].split(
        "async function executePreview", 1
    )[0]
    hard_stop = demo_js.split("async function executeHardStop() {", 1)[1].split(
        "async function refreshActivity", 1
    )[0]
    recording = demo_js.split("async function startRecording() {", 1)[1].split(
        "function stopRecording", 1
    )[0]

    assert "activeAsrAbortController?.abort();" in demo_js
    assert "signal: controller.signal" in audio_preview
    assert "generation !== recognitionGeneration" in audio_preview
    assert "!recognitionIsActive()" in demo_js
    assert "cancelPendingRecognition();" in hard_stop
    assert "cancelPendingAssistantSpeech();" in hard_stop
    assert "cancelPendingRecognition();" in recording
    assert "abortButton.disabled = false;" in demo_js
