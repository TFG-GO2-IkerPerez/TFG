from __future__ import annotations

import json
import mimetypes
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def _timestamp_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _event_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return f"{stamp}-{uuid4().hex[:8]}"


def _safe_dump(path: Path, payload: dict[str, object]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


_EVENT_ID_PATTERN = re.compile(r"^\d{8}T\d{12}Z-[0-9a-f]{8}$")
_SAFE_AUDIO_SUFFIX_PATTERN = re.compile(r"^\.[a-z0-9]{1,10}$")


def _guess_suffix(filename: str | None, mime_type: str | None) -> str:
    suffix: str | None = None
    if filename:
        suffix = Path(filename).suffix.strip().lower()

    if not suffix and mime_type:
        guessed = mimetypes.guess_extension(mime_type.split(";")[0].strip())
        if guessed:
            suffix = guessed.lower()

    if suffix and _SAFE_AUDIO_SUFFIX_PATTERN.fullmatch(suffix):
        return suffix

    return ".bin"


class ActivityStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.audio_dir = root / "audio"
        self.events_dir = root / "events"
        self.root.mkdir(parents=True, exist_ok=True)
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        self.events_dir.mkdir(parents=True, exist_ok=True)

    def record_event(
        self,
        *,
        run_id: str,
        command_id: str,
        mode: str,
        input_type: str,
        source: str,
        auto_confirm: bool,
        request_filename: str | None = None,
        request_mime_type: str | None = None,
        request_size_bytes: int | None = None,
        audio_bytes: bytes | None = None,
        transcription: dict[str, object] | None = None,
        command: dict[str, object] | None = None,
        outcome: dict[str, object] | None = None,
        outcome_summary: dict[str, object] | None = None,
        durations: dict[str, object] | None = None,
        error_code: str | None = None,
        error: str | None = None,
    ) -> dict[str, object]:
        event_id = _event_id()
        audio_filename: str | None = None
        if audio_bytes is not None:
            suffix = _guess_suffix(request_filename, request_mime_type)
            audio_filename = f"{event_id}{suffix}"
            (self.audio_dir / audio_filename).write_bytes(audio_bytes)

        payload: dict[str, object] = {
            "event_id": event_id,
            "timestamp_utc": _timestamp_utc(),
            "run_id": run_id,
            "command_id": command_id,
            "mode": mode,
            "input_type": input_type,
            "source": source,
            "auto_confirm": auto_confirm,
            "request": {
                "filename": request_filename,
                "mime_type": request_mime_type,
                "size_bytes": request_size_bytes,
            },
            "audio_file": audio_filename,
            "transcription": transcription,
            "command": command,
            "outcome": outcome,
            "outcome_summary": outcome_summary,
            "durations": durations,
            "error_code": error_code,
            "error": error,
        }
        _safe_dump(self.events_dir / f"{event_id}.json", payload)
        return self._decorate(payload)

    def recent(self, limit: int) -> list[dict[str, object]]:
        event_files = sorted(self.events_dir.glob("*.json"), reverse=True)[:limit]
        items: list[dict[str, object]] = []
        for path in event_files:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            items.append(self._decorate(raw))
        return items

    def get_event(self, event_id: str) -> dict[str, object] | None:
        path = self._resolve_event_path(event_id)
        if path is None:
            return None
        if not path.exists():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        return self._decorate(raw)

    def get_audio_path(self, event_id: str) -> Path | None:
        event = self.get_event(event_id)
        if not event:
            return None
        audio_file = event.get("audio_file")
        if not audio_file:
            return None
        path = self._resolve_audio_path(str(audio_file))
        if path is None:
            return None
        return path if path.exists() else None

    def _decorate(self, payload: dict[str, object]) -> dict[str, object]:
        event_id = str(payload["event_id"])
        audio_file = payload.get("audio_file")
        payload["event_url"] = f"/api/activity/events/{event_id}"
        payload["audio_url"] = f"/api/activity/audio/{event_id}" if audio_file else None
        return payload

    def _resolve_event_path(self, event_id: str) -> Path | None:
        if not _EVENT_ID_PATTERN.fullmatch(event_id):
            return None
        return self._resolve_within(self.events_dir, f"{event_id}.json")

    def _resolve_audio_path(self, audio_file: str) -> Path | None:
        audio_path = Path(audio_file)
        if audio_path.name != audio_file:
            return None
        if not _SAFE_AUDIO_SUFFIX_PATTERN.fullmatch(audio_path.suffix.lower()):
            return None
        return self._resolve_within(self.audio_dir, audio_file)

    def _resolve_within(self, parent: Path, relative_name: str) -> Path | None:
        parent_resolved = parent.resolve()
        resolved_path = (parent / relative_name).resolve()
        if not resolved_path.is_relative_to(parent_resolved):
            return None
        return resolved_path
