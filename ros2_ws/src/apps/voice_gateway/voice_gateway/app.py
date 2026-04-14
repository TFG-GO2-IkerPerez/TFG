from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from intent_parser import RuleIntentParser
from task_manager import TaskManager

from .activity_store import ActivityStore
from .asr import build_transcriber
from .config import GatewaySettings, get_settings
from .ros_client import RosOrchestratorClient


class TextCommandRequest(BaseModel):
    text: str
    auto_confirm: bool = False
    source: str = "text"


def _dump_model(model: BaseModel) -> dict[str, object]:
    if hasattr(model, "model_dump"):
        return model.model_dump()
    return model.dict()


def create_app(settings: GatewaySettings | None = None) -> FastAPI:
    resolved_settings = settings or get_settings()
    app = FastAPI(title="TFG Voice Gateway", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    parser = RuleIntentParser()
    task_manager = TaskManager(log_path=resolved_settings.command_log_path)
    transcriber = build_transcriber(resolved_settings)
    activity_store = ActivityStore(resolved_settings.activity_root)
    ros_client = (
        RosOrchestratorClient(
            resolved_settings.ros_service_name, language=resolved_settings.language
        )
        if resolved_settings.use_ros_orchestrator
        else None
    )

    app.state.settings = resolved_settings
    app.state.parser = parser
    app.state.task_manager = task_manager
    app.state.transcriber = transcriber
    app.state.ros_client = ros_client
    app.state.activity_store = activity_store

    static_dir = Path(resolved_settings.static_dir)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(static_dir / "favicon.svg", media_type="image/svg+xml")

    @app.get("/api/health")
    async def health() -> dict[str, object]:
        return {
            "status": "ok",
            "transcriber": resolved_settings.transcriber_backend,
            "language": resolved_settings.language,
            "ros_orchestrator": resolved_settings.use_ros_orchestrator,
        }

    @app.get("/api/status")
    async def status() -> dict[str, object]:
        if ros_client is not None:
            return {
                "mode": "ros_service_proxy",
                "service_name": resolved_settings.ros_service_name,
                "activity_root": str(resolved_settings.activity_root),
            }
        snapshot = task_manager.snapshot()
        snapshot["activity_root"] = str(resolved_settings.activity_root)
        return snapshot

    @app.get("/api/activity/recent")
    async def activity_recent(limit: int | None = None) -> dict[str, object]:
        resolved_limit = limit or resolved_settings.activity_recent_limit
        return {
            "items": activity_store.recent(max(1, min(resolved_limit, 50))),
            "root": str(resolved_settings.activity_root),
        }

    @app.get("/api/activity/events/{event_id}")
    async def activity_event(event_id: str) -> dict[str, object]:
        event = activity_store.get_event(event_id)
        if event is None:
            raise HTTPException(status_code=404, detail="No existe ese evento.")
        return event

    @app.get("/api/activity/audio/{event_id}")
    async def activity_audio(event_id: str) -> FileResponse:
        audio_path = activity_store.get_audio_path(event_id)
        if audio_path is None:
            raise HTTPException(
                status_code=404, detail="No existe audio para ese evento."
            )
        return FileResponse(audio_path)

    @app.post("/api/text-command")
    async def text_command(request: TextCommandRequest) -> dict[str, object]:
        if ros_client is not None:
            payload = ros_client.submit_text_command(
                text=request.text,
                source=request.source,
                auto_confirm=request.auto_confirm,
            )
            activity_store.record_event(
                input_type="text",
                source=request.source,
                auto_confirm=request.auto_confirm,
                request_size_bytes=len(request.text.encode("utf-8")),
                transcription=payload.get("transcription"),
                command=payload.get("command"),
                outcome=payload.get("outcome"),
            )
            return payload

        command = parser.parse(request.text, source=request.source)
        outcome = task_manager.handle_command(
            command, auto_confirm=request.auto_confirm
        )
        payload = {
            "transcription": {
                "backend": "text",
                "transcript": request.text,
                "language": resolved_settings.language,
            },
            "command": _dump_model(command),
            "outcome": _dump_model(outcome),
        }
        activity_store.record_event(
            input_type="text",
            source=request.source,
            auto_confirm=request.auto_confirm,
            request_size_bytes=len(request.text.encode("utf-8")),
            transcription=payload["transcription"],
            command=payload["command"],
            outcome=payload["outcome"],
        )
        return payload

    @app.post("/api/audio-command")
    async def audio_command(
        audio: Annotated[UploadFile, File()],
        auto_confirm: Annotated[bool, Form()] = False,
        mock_transcript: Annotated[str | None, Form()] = None,
    ) -> dict[str, object]:
        audio_bytes = await audio.read()
        if not audio_bytes:
            raise HTTPException(
                status_code=400, detail="El archivo de audio esta vacio."
            )

        request_filename = audio.filename or "audio.webm"
        request_mime_type = audio.content_type or "application/octet-stream"

        try:
            transcription = transcriber.transcribe(
                audio_bytes,
                filename=request_filename,
                mime_type=request_mime_type,
                mock_transcript=mock_transcript,
            )
        except RuntimeError as exc:
            activity_store.record_event(
                input_type="audio",
                source="audio",
                auto_confirm=auto_confirm,
                request_filename=request_filename,
                request_mime_type=request_mime_type,
                request_size_bytes=len(audio_bytes),
                audio_bytes=audio_bytes,
                error=str(exc),
            )
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        if ros_client is not None:
            payload = ros_client.submit_text_command(
                text=transcription.transcript,
                source="audio",
                auto_confirm=auto_confirm,
            )
            payload["transcription"] = _dump_model(transcription)
            activity_store.record_event(
                input_type="audio",
                source="audio",
                auto_confirm=auto_confirm,
                request_filename=request_filename,
                request_mime_type=request_mime_type,
                request_size_bytes=len(audio_bytes),
                audio_bytes=audio_bytes,
                transcription=payload.get("transcription"),
                command=payload.get("command"),
                outcome=payload.get("outcome"),
            )
            return payload

        command = parser.parse(transcription.transcript, source="audio")
        outcome = task_manager.handle_command(command, auto_confirm=auto_confirm)
        payload = {
            "transcription": _dump_model(transcription),
            "command": _dump_model(command),
            "outcome": _dump_model(outcome),
        }
        activity_store.record_event(
            input_type="audio",
            source="audio",
            auto_confirm=auto_confirm,
            request_filename=request_filename,
            request_mime_type=request_mime_type,
            request_size_bytes=len(audio_bytes),
            audio_bytes=audio_bytes,
            transcription=payload["transcription"],
            command=payload["command"],
            outcome=payload["outcome"],
        )
        return payload

    return app


app = create_app()
