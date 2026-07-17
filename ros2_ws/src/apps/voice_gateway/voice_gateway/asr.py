from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from threading import Event
from time import monotonic
from typing import Any, Optional

import httpx
from pydantic import BaseModel

from .config import GatewaySettings


class TranscriptionResult(BaseModel):
    backend: str
    transcript: str
    language: Optional[str] = None


class TranscriptionCancelled(RuntimeError):
    """Raised when an in-flight transcription is cooperatively cancelled."""


def _raise_if_cancelled(cancel_event: Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise TranscriptionCancelled(
            "Transcripcion cancelada por una orden prioritaria."
        )


def _stop_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.communicate(timeout=0.5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()


def _run_cancellable_command(
    command: list[str], *, timeout_seconds: float, cancel_event: Event | None
) -> None:
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    deadline = monotonic() + timeout_seconds
    try:
        while True:
            _raise_if_cancelled(cancel_event)
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(command, timeout_seconds)
            try:
                stdout, stderr = process.communicate(timeout=min(0.05, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
    except (TranscriptionCancelled, subprocess.TimeoutExpired):
        _stop_process(process)
        raise
    if process.returncode:
        raise subprocess.CalledProcessError(
            process.returncode,
            command,
            output=stdout,
            stderr=stderr,
        )


class BaseTranscriber:
    def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        mock_transcript: str | None = None,
        cancel_event: Event | None = None,
    ) -> TranscriptionResult:
        raise NotImplementedError


class MockTranscriber(BaseTranscriber):
    def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        mock_transcript: str | None = None,
        cancel_event: Event | None = None,
    ) -> TranscriptionResult:
        _raise_if_cancelled(cancel_event)
        transcript = (
            mock_transcript or f"audio recibido ({filename}, {len(audio_bytes)} bytes)"
        )
        return TranscriptionResult(backend="mock", transcript=transcript, language="es")


def _module_available(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, AttributeError, ValueError):
        # A preloaded module may not expose an import spec in embedded/test runtimes.
        return module_name in sys.modules


def _path_like_model_reference(value: str) -> bool:
    stripped = value.strip()
    return stripped.startswith(("/", ".", "~")) or "/" in stripped or "\\" in stripped


def _resolve_faster_whisper_model(settings: GatewaySettings) -> tuple[str, bool, bool]:
    model = settings.faster_whisper_model.strip()
    model_is_path = _path_like_model_reference(model)
    if not model_is_path:
        return model, False, False
    resolved_model_path = Path(model).expanduser()
    return str(resolved_model_path), True, resolved_model_path.exists()


def _cuda_available() -> bool:
    """Probe CTranslate2 locally; model construction remains the final authority."""

    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except (ImportError, OSError, RuntimeError):
        return False


def _faster_whisper_runtime_candidates(
    settings: GatewaySettings,
) -> list[tuple[str, str]]:
    requested_device = settings.faster_whisper_device.strip().lower() or "auto"
    requested_compute_type = settings.faster_whisper_compute_type.strip() or "int8"
    candidates: list[tuple[str, str]] = []

    if requested_device == "auto":
        if _cuda_available():
            candidates.append(("cuda", requested_compute_type))
        candidates.append(("cpu", "int8"))
    else:
        candidates.append((requested_device, requested_compute_type))

    if (
        settings.faster_whisper_cpu_fallback
        and requested_device != "cpu"
        and ("cpu", "int8") not in candidates
    ):
        candidates.append(("cpu", "int8"))
    return candidates


def transcriber_status(
    settings: GatewaySettings,
    transcriber: BaseTranscriber | None = None,
) -> dict[str, object]:
    backend = settings.transcriber_backend.strip().lower()
    active_class = transcriber.__class__.__name__ if transcriber is not None else None
    payload: dict[str, object] = {
        "schema": "tfg.voice_gateway.asr.status.v1",
        "backend": backend,
        "active_backend_class": active_class,
        "language": settings.language,
        "execution_boundary": {
            "may_publish_ros": False,
            "may_call_task_manager": False,
            "may_generate_motion_command": False,
            "role": "audio_to_text_only",
        },
        "local_first": backend in {"mock", "faster_whisper", "vosk"},
        "cloud_required": backend in {"openai", "openai_transcribe"},
        "requires_network": False,
        "available": False,
        "offline_ready": False,
        "release_ready": False,
        "warnings": [],
        "config": {},
    }

    warnings: list[str] = []
    config: dict[str, object] = {}

    if backend == "mock":
        payload.update(
            {
                "available": True,
                "offline_ready": True,
                "release_ready": True,
                "mode": "deterministic_mock",
                "reason": "Backend mock siempre disponible para tests y demo sin audio real.",
            }
        )
    elif backend == "faster_whisper":
        package_available = _module_available("faster_whisper")
        model_path, model_is_path, model_path_exists = _resolve_faster_whisper_model(
            settings
        )
        model_download_allowed = settings.faster_whisper_allow_model_download
        if model_is_path:
            if not model_path_exists:
                warnings.append("La ruta local del modelo faster-whisper no existe.")
        else:
            if model_download_allowed:
                warnings.append(
                    "El modelo faster-whisper no es una ruta local; puede resolver "
                    "cache o intentar descarga fuera del contrato offline."
                )
            else:
                warnings.append(
                    "El modelo faster-whisper no es una ruta local y el runtime "
                    "bloqueara el arranque para evitar descargas en demo."
                )
        if not package_available:
            warnings.append("El paquete faster-whisper no esta instalado.")
        preloaded = isinstance(transcriber, FasterWhisperTranscriber)
        runtime_start_allowed = package_available and (
            (model_is_path and model_path_exists)
            or (not model_is_path and model_download_allowed)
        )
        config = {
            "model": settings.faster_whisper_model.strip(),
            "model_reference": model_path,
            "model_is_local_path": model_is_path,
            "model_path": model_path if model_is_path else None,
            "model_path_exists": model_path_exists if model_is_path else None,
            "model_download_allowed": model_download_allowed,
            "runtime_start_allowed": runtime_start_allowed,
            "device": settings.faster_whisper_device,
            "compute_type": settings.faster_whisper_compute_type,
            "cpu_fallback_enabled": settings.faster_whisper_cpu_fallback,
            "preloaded": preloaded,
            "selected_device": (
                transcriber.selected_device
                if isinstance(transcriber, FasterWhisperTranscriber)
                else None
            ),
            "selected_compute_type": (
                transcriber.selected_compute_type
                if isinstance(transcriber, FasterWhisperTranscriber)
                else None
            ),
            "vad_filter": settings.faster_whisper_vad_filter,
            "beam_size": settings.faster_whisper_beam_size,
            "package_available": package_available,
        }
        payload.update(
            {
                "available": preloaded or runtime_start_allowed,
                "offline_ready": preloaded
                or (package_available and model_is_path and model_path_exists),
                "release_ready": preloaded
                or (package_available and model_is_path and model_path_exists),
                "requires_network": not model_is_path,
                "mode": "local_asr",
                "reason": (
                    "faster-whisper es valido para ASR local si el paquete y una ruta "
                    "de modelo local existen antes de la demo."
                ),
            }
        )
    elif backend in {"openai", "openai_transcribe"}:
        configured = bool(settings.openai_api_key.strip())
        if not configured:
            warnings.append("OPENAI_API_KEY no esta configurada.")
        payload.update(
            {
                "available": configured,
                "offline_ready": False,
                "release_ready": False,
                "requires_network": True,
                "mode": "cloud_asr",
                "reason": (
                    "ASR cloud solo es aceptable como opcion explicita; la demo "
                    "critica debe conservar fallback local/mock."
                ),
            }
        )
        config = {
            "model": settings.openai_transcribe_model,
            "base_url_configured": bool(settings.openai_base_url.strip()),
            "api_key_configured": configured,
        }
    elif backend == "vosk":
        package_available = _module_available("vosk")
        model_path = Path(settings.vosk_model_path).expanduser()
        model_path_configured = bool(settings.vosk_model_path.strip())
        model_path_exists = model_path.exists() if model_path_configured else False
        if not package_available:
            warnings.append("El paquete vosk no esta instalado.")
        if not model_path_configured:
            warnings.append("VOICE_GATEWAY_VOSK_MODEL_PATH no esta configurado.")
        elif not model_path_exists:
            warnings.append("La ruta local del modelo Vosk no existe.")
        config = {
            "model_path": str(model_path) if model_path_configured else None,
            "model_path_exists": model_path_exists if model_path_configured else None,
            "sample_rate_hz": settings.vosk_sample_rate_hz,
            "package_available": package_available,
        }
        payload.update(
            {
                "available": package_available
                and model_path_configured
                and model_path_exists,
                "offline_ready": package_available
                and model_path_configured
                and model_path_exists,
                "release_ready": package_available
                and model_path_configured
                and model_path_exists,
                "mode": "local_asr",
                "reason": "Vosk requiere paquete y modelo local preinstalados.",
            }
        )
    else:
        warnings.append(f"Backend ASR desconocido: {backend or '<vacio>'}.")
        payload.update(
            {
                "mode": "unknown",
                "reason": "Configura VOICE_GATEWAY_TRANSCRIBER=mock, faster_whisper, vosk u openai.",
            }
        )

    payload["warnings"] = warnings
    payload["config"] = config
    return payload


class OpenAITranscriber(BaseTranscriber):
    def __init__(self, settings: GatewaySettings) -> None:
        if not settings.openai_api_key:
            raise RuntimeError(
                "OPENAI_API_KEY no esta configurado. "
                "Usa VOICE_GATEWAY_TRANSCRIBER=mock o faster_whisper para demo local."
            )
        self.settings = settings

    def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        mock_transcript: str | None = None,
        cancel_event: Event | None = None,
    ) -> TranscriptionResult:
        _raise_if_cancelled(cancel_event)
        if mock_transcript:
            return TranscriptionResult(
                backend="openai_mock_override",
                transcript=mock_transcript,
                language=self.settings.language,
            )

        url = f"{self.settings.openai_base_url.rstrip('/')}/audio/transcriptions"
        headers = {"Authorization": f"Bearer {self.settings.openai_api_key}"}
        data = {
            "model": self.settings.openai_transcribe_model,
            "language": self.settings.language,
        }
        files = {
            "file": (
                filename or "voice-command.webm",
                audio_bytes,
                mime_type or "application/octet-stream",
            )
        }

        try:
            with httpx.Client(timeout=self.settings.asr_timeout_seconds) as client:
                response = client.post(url, headers=headers, data=data, files=files)
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RuntimeError(f"OpenAI transcription failed: {exc}") from exc

        _raise_if_cancelled(cancel_event)
        payload: dict[str, Any] = response.json()
        transcript = str(payload.get("text", "")).strip()
        if not transcript:
            raise RuntimeError("OpenAI transcription returned an empty transcript.")

        return TranscriptionResult(
            backend="openai",
            transcript=transcript,
            language=self.settings.language,
        )


class FasterWhisperTranscriber(BaseTranscriber):
    def __init__(self, settings: GatewaySettings) -> None:
        model_reference, model_is_path, model_path_exists = (
            _resolve_faster_whisper_model(settings)
        )
        if model_is_path and not model_path_exists:
            raise RuntimeError(
                "VOICE_GATEWAY_FASTER_WHISPER_MODEL apunta a una ruta local "
                f"inexistente: {model_reference}"
            )
        if not model_is_path and not settings.faster_whisper_allow_model_download:
            raise RuntimeError(
                "VOICE_GATEWAY_FASTER_WHISPER_MODEL debe apuntar a una ruta local "
                "existente para evitar descargas en runtime. Prepara el modelo "
                "antes de la demo o usa "
                "VOICE_GATEWAY_FASTER_WHISPER_ALLOW_MODEL_DOWNLOAD=1 solo en una "
                "fase de preparacion controlada."
            )
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise RuntimeError(
                "faster-whisper no esta instalado en este entorno. "
                "Usa VOICE_GATEWAY_TRANSCRIBER=mock o instala el paquete en Ubuntu."
            ) from exc

        self.settings = settings
        errors: list[str] = []
        for device, compute_type in _faster_whisper_runtime_candidates(settings):
            try:
                self.model = WhisperModel(
                    model_reference,
                    device=device,
                    compute_type=compute_type,
                )
                self.selected_device = device
                self.selected_compute_type = compute_type
                break
            except (OSError, RuntimeError, ValueError) as exc:
                errors.append(f"{device}/{compute_type}: {exc}")
        else:
            detail = "; ".join(errors[-2:]) or "sin detalle del runtime"
            raise RuntimeError(
                "No se pudo precargar faster-whisper local con el dispositivo "
                f"configurado ni el fallback CPU: {detail}"
            )

    def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        mock_transcript: str | None = None,
        cancel_event: Event | None = None,
    ) -> TranscriptionResult:
        _raise_if_cancelled(cancel_event)
        suffix = Path(filename).suffix or ".webm"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
            handle.write(audio_bytes)
            temp_path = Path(handle.name)

        try:
            segments, info = self.model.transcribe(
                str(temp_path),
                language=self.settings.language,
                beam_size=self.settings.faster_whisper_beam_size,
                vad_filter=self.settings.faster_whisper_vad_filter,
                vad_parameters=(
                    {
                        "min_silence_duration_ms": (
                            self.settings.faster_whisper_vad_min_silence_ms
                        ),
                        "speech_pad_ms": (
                            self.settings.faster_whisper_vad_speech_pad_ms
                        ),
                    }
                    if self.settings.faster_whisper_vad_filter
                    else None
                ),
                condition_on_previous_text=False,
                initial_prompt=self.settings.faster_whisper_initial_prompt or None,
            )
            transcript_parts: list[str] = []
            for segment in segments:
                _raise_if_cancelled(cancel_event)
                transcript_parts.append(segment.text.strip())
            _raise_if_cancelled(cancel_event)
            transcript = " ".join(transcript_parts).strip()
            return TranscriptionResult(
                backend="faster_whisper",
                transcript=transcript,
                language=getattr(info, "language", self.settings.language),
            )
        finally:
            temp_path.unlink(missing_ok=True)


class VoskTranscriber(BaseTranscriber):
    def __init__(self, settings: GatewaySettings) -> None:
        try:
            from vosk import KaldiRecognizer, Model
        except ImportError as exc:
            raise RuntimeError(
                "vosk no esta instalado en este entorno. "
                "Usa VOICE_GATEWAY_TRANSCRIBER=mock o instala el paquete en Ubuntu."
            ) from exc

        if not settings.vosk_model_path:
            raise RuntimeError(
                "VOICE_GATEWAY_VOSK_MODEL_PATH no esta configurado. "
                "Apunta a un directorio de modelo Vosk valido en Ubuntu."
            )

        model_path = Path(settings.vosk_model_path).expanduser()
        if not model_path.exists():
            raise RuntimeError(f"El modelo Vosk no existe: {model_path}")

        self.settings = settings
        self.Model = Model
        self.KaldiRecognizer = KaldiRecognizer
        self.model_path = model_path
        self.model = Model(str(model_path))

    def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        mock_transcript: str | None = None,
        cancel_event: Event | None = None,
    ) -> TranscriptionResult:
        _raise_if_cancelled(cancel_event)
        suffix = Path(filename).suffix or ".webm"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as input_handle:
            input_handle.write(audio_bytes)
            input_path = Path(input_handle.name)

        with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as output_handle:
            output_path = Path(output_handle.name)

        ffmpeg_command = [
            "ffmpeg",
            "-y",
            "-i",
            str(input_path),
            "-ac",
            "1",
            "-ar",
            str(self.settings.vosk_sample_rate_hz),
            "-f",
            "wav",
            str(output_path),
        ]

        try:
            _run_cancellable_command(
                ffmpeg_command,
                timeout_seconds=self.settings.asr_timeout_seconds,
                cancel_event=cancel_event,
            )
            _raise_if_cancelled(cancel_event)
            with wave.open(str(output_path), "rb") as wav_file:
                recognizer = self.KaldiRecognizer(self.model, wav_file.getframerate())
                while True:
                    _raise_if_cancelled(cancel_event)
                    chunk = wav_file.readframes(4000)
                    if not chunk:
                        break
                    recognizer.AcceptWaveform(chunk)

                final_result = json.loads(recognizer.FinalResult() or "{}")
                transcript = final_result.get("text", "").strip()

            return TranscriptionResult(
                backend="vosk",
                transcript=transcript,
                language=self.settings.language,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(
                "ffmpeg no esta disponible en Ubuntu. Instala ffmpeg antes de usar Vosk."
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                "ffmpeg agoto el tiempo maximo de transcripcion."
            ) from exc
        except subprocess.CalledProcessError as exc:
            stderr = (exc.stderr or exc.stdout or b"").decode("utf-8", errors="replace")
            detail = stderr.strip()[-300:] or "sin salida de error"
            raise RuntimeError(f"ffmpeg fallo al convertir el audio: {detail}") from exc
        finally:
            input_path.unlink(missing_ok=True)
            output_path.unlink(missing_ok=True)


def build_transcriber(settings: GatewaySettings) -> BaseTranscriber:
    if settings.transcriber_backend in {"openai", "openai_transcribe"}:
        return OpenAITranscriber(settings)
    if settings.transcriber_backend == "faster_whisper":
        return FasterWhisperTranscriber(settings)
    if settings.transcriber_backend == "vosk":
        return VoskTranscriber(settings)
    return MockTranscriber()
