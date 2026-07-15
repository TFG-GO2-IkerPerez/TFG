from __future__ import annotations

import re
import shlex
import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from time import monotonic

from .config import GatewaySettings


_SAFE_AUDIO_NAME = re.compile(r"^[a-zA-Z0-9_.-]+\.wav$")
_PROCESS_POLL_SECONDS = 0.05


class TTSCancelled(RuntimeError):
    """Raised when an in-flight synthesis is cooperatively cancelled."""


def _raise_if_cancelled(cancel_event: Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise TTSCancelled("Sintesis de voz cancelada por una orden prioritaria.")


def _stop_process(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.communicate(timeout=0.5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()


@dataclass(frozen=True)
class TTSStatus:
    backend: str
    available: bool
    provider: str
    reason: str
    output_root: str
    model_path: str | None = None
    command: str | None = None


@dataclass(frozen=True)
class TTSResult:
    backend: str
    spoken: bool
    text: str
    audio_url: str | None
    reason: str


class TTSService:
    """Server-side TTS facade with deterministic local Piper support."""

    def __init__(self, settings: GatewaySettings) -> None:
        self._settings = settings
        self._output_root = settings.tts_output_root.resolve()

    @property
    def output_root(self) -> Path:
        return self._output_root

    def status(self) -> TTSStatus:
        backend = self._settings.tts_backend or "piper"
        if backend in {"browser", "webspeech"}:
            return TTSStatus(
                backend="browser",
                available=False,
                provider="unsupported_browser_tts",
                reason=(
                    "SpeechSynthesis del navegador no esta permitido; configura Piper "
                    "local o desactiva TTS."
                ),
                output_root=str(self._output_root),
            )
        if backend == "disabled":
            return TTSStatus(
                backend="disabled",
                available=False,
                provider="none",
                reason="TTS desactivado por configuracion.",
                output_root=str(self._output_root),
            )
        if backend != "piper":
            return TTSStatus(
                backend=backend,
                available=False,
                provider="unknown",
                reason=f"Backend TTS no soportado: {backend}",
                output_root=str(self._output_root),
            )
        command = self._resolve_piper_command()
        model_path = self._settings.piper_model_path.expanduser()
        if command is None:
            return TTSStatus(
                backend="piper",
                available=False,
                provider="piper_local",
                reason="No se encontro el ejecutable piper. Ejecuta scripts/bootstrap_ubuntu_tts_piper.sh.",
                output_root=str(self._output_root),
                model_path=str(model_path),
                command=self._settings.piper_command,
            )
        if not model_path.exists():
            return TTSStatus(
                backend="piper",
                available=False,
                provider="piper_local",
                reason="No se encontro el modelo de voz Piper configurado.",
                output_root=str(self._output_root),
                model_path=str(model_path),
                command=command,
            )
        return TTSStatus(
            backend="piper",
            available=True,
            provider="piper_local",
            reason="Piper local disponible.",
            output_root=str(self._output_root),
            model_path=str(model_path),
            command=" ".join(command),
        )

    def speak(self, text: str, *, cancel_event: Event | None = None) -> TTSResult:
        _raise_if_cancelled(cancel_event)
        clean = " ".join(str(text or "").split())
        if not clean:
            raise ValueError("El texto TTS no puede estar vacio.")
        if len(clean) > self._settings.tts_max_chars:
            clean = clean[: self._settings.tts_max_chars].rstrip() + "..."

        status = self.status()
        if status.backend == "browser":
            return TTSResult(
                backend="browser",
                spoken=False,
                text=clean,
                audio_url=None,
                # Retained response code for API compatibility; no browser speech is run.
                reason="client_browser_fallback",
            )
        if status.backend == "disabled":
            return TTSResult(
                backend="disabled",
                spoken=False,
                text=clean,
                audio_url=None,
                reason=status.reason,
            )
        if status.backend != "piper" or not status.available:
            return TTSResult(
                backend=status.backend,
                spoken=False,
                text=clean,
                audio_url=None,
                reason=status.reason,
            )

        self._output_root.mkdir(parents=True, exist_ok=True)
        filename = f"tts-{uuid.uuid4().hex}.wav"
        output_path = self._output_root / filename
        command = self._build_piper_command(output_path)
        process: subprocess.Popen[str] | None = None
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            deadline = monotonic() + self._settings.piper_timeout_seconds
            process_input: str | None = clean
            while True:
                _raise_if_cancelled(cancel_event)
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(
                        command, self._settings.piper_timeout_seconds
                    )
                try:
                    stdout, stderr = process.communicate(
                        input=process_input,
                        timeout=min(_PROCESS_POLL_SECONDS, remaining),
                    )
                    break
                except subprocess.TimeoutExpired:
                    process_input = None
            if process.returncode:
                raise subprocess.CalledProcessError(
                    process.returncode,
                    command,
                    output=stdout,
                    stderr=stderr,
                )
            _raise_if_cancelled(cancel_event)
        except TTSCancelled:
            if process is not None:
                _stop_process(process)
            output_path.unlink(missing_ok=True)
            raise
        except subprocess.TimeoutExpired as exc:
            if process is not None:
                _stop_process(process)
            output_path.unlink(missing_ok=True)
            raise RuntimeError("Piper agoto el tiempo maximo de sintesis.") from exc
        except subprocess.CalledProcessError as exc:
            output_path.unlink(missing_ok=True)
            stderr = (exc.stderr or exc.stdout or "").strip()
            detail = stderr[-300:] if stderr else "sin salida de error"
            raise RuntimeError(f"Piper fallo al generar audio: {detail}") from exc
        except OSError as exc:
            output_path.unlink(missing_ok=True)
            raise RuntimeError(f"No se pudo iniciar Piper: {exc}") from exc

        if not output_path.exists() or output_path.stat().st_size == 0:
            output_path.unlink(missing_ok=True)
            raise RuntimeError("Piper no genero un WAV valido.")
        return TTSResult(
            backend="piper",
            spoken=True,
            text=clean,
            audio_url=f"/api/tts/audio/{filename}",
            reason="server_audio_ready",
        )

    def resolve_audio_path(self, filename: str) -> Path:
        if not _SAFE_AUDIO_NAME.match(filename):
            raise ValueError("Nombre de audio TTS no valido.")
        candidate = (self._output_root / filename).resolve()
        if candidate.parent != self._output_root:
            raise ValueError("Ruta de audio TTS fuera del directorio permitido.")
        return candidate

    def _resolve_piper_command(self) -> list[str] | None:
        command = self._settings.piper_command
        if command:
            parts = shlex.split(command)
            if not parts:
                return None
            executable = parts[0]
            path = Path(executable).expanduser()
            if path.exists():
                return [str(path), *parts[1:]]
            resolved = shutil.which(executable)
            if resolved:
                return [resolved, *parts[1:]]
            return None
        resolved = shutil.which("piper")
        return [resolved] if resolved else None

    def _build_piper_command(self, output_path: Path) -> list[str]:
        command = self._resolve_piper_command()
        if command is None:
            raise RuntimeError("Piper no esta disponible.")
        args = [
            *command,
            "--model",
            str(self._settings.piper_model_path.expanduser()),
            "--output_file",
            str(output_path),
            "--length_scale",
            str(self._settings.piper_length_scale),
            "--noise_scale",
            str(self._settings.piper_noise_scale),
            "--noise_w",
            str(self._settings.piper_noise_w),
        ]
        config_path = self._settings.piper_config_path
        if str(config_path) not in {"", "."} and config_path.expanduser().exists():
            args.extend(["--config", str(config_path.expanduser())])
        if self._settings.piper_speaker is not None:
            args.extend(["--speaker", str(self._settings.piper_speaker)])
        return args
