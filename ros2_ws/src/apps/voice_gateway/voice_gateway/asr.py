from __future__ import annotations

import json
import subprocess
import tempfile
import wave
from pathlib import Path

from pydantic import BaseModel

from .config import GatewaySettings


class TranscriptionResult(BaseModel):
    backend: str
    transcript: str
    language: str | None = None


class BaseTranscriber:
    def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        mock_transcript: str | None = None,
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
    ) -> TranscriptionResult:
        transcript = (
            mock_transcript or f"audio recibido ({filename}, {len(audio_bytes)} bytes)"
        )
        return TranscriptionResult(backend="mock", transcript=transcript, language="es")


class FasterWhisperTranscriber(BaseTranscriber):
    def __init__(self, settings: GatewaySettings) -> None:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise RuntimeError(
                "faster-whisper no esta instalado en este entorno. "
                "Usa VOICE_GATEWAY_TRANSCRIBER=mock o instala el paquete en Ubuntu."
            ) from exc

        self.settings = settings
        self.model = WhisperModel(
            settings.faster_whisper_model,
            device=settings.faster_whisper_device,
            compute_type=settings.faster_whisper_compute_type,
        )

    def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        mock_transcript: str | None = None,
    ) -> TranscriptionResult:
        suffix = Path(filename).suffix or ".webm"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
            handle.write(audio_bytes)
            temp_path = Path(handle.name)

        try:
            segments, info = self.model.transcribe(
                str(temp_path), language=self.settings.language
            )
            transcript = " ".join(segment.text.strip() for segment in segments).strip()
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
    ) -> TranscriptionResult:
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
            subprocess.run(ffmpeg_command, check=True, capture_output=True)
            with wave.open(str(output_path), "rb") as wav_file:
                recognizer = self.KaldiRecognizer(self.model, wav_file.getframerate())
                while True:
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
        finally:
            input_path.unlink(missing_ok=True)
            output_path.unlink(missing_ok=True)


def build_transcriber(settings: GatewaySettings) -> BaseTranscriber:
    if settings.transcriber_backend == "faster_whisper":
        return FasterWhisperTranscriber(settings)
    if settings.transcriber_backend == "vosk":
        return VoskTranscriber(settings)
    return MockTranscriber()
