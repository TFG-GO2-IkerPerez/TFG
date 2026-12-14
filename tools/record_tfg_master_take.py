#!/usr/bin/env python3
"""Direct and record a reproducible, simulation-only TFG master take."""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from ctypes.util import find_library
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from configure_obs_production import ObsClient, _load_websocket_password


REPO_ROOT = Path(__file__).resolve().parents[1]
CONTROL_STATE_URL = "http://127.0.0.1:8010/api/control/state"
GATEWAY_HEALTH_URL = "http://127.0.0.1:8000/api/health"
TEXT_COMMAND_URL = "http://127.0.0.1:8000/api/text-command"
DIALOGUE_TURN_URL = "http://127.0.0.1:8000/api/dialogue-turn"
TERMINAL_PHASES = {"completed", "failed", "canceled"}
PROGRESS_PATH = REPO_ROOT / "var" / "video_production" / "master_take_progress.json"


@dataclass(frozen=True)
class SceneBeat:
    scene: str
    seconds: float


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: float = 8.0,
) -> dict[str, Any]:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            decoded = json.loads(response.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"HTTP local no disponible para {url}: {exc}") from exc
    if not isinstance(decoded, dict):
        raise RuntimeError(f"Respuesta local no estructurada para {url}")
    return decoded


class X11CameraController:
    """Small XTest helper used only to move the Gazebo GUI camera."""

    def __init__(self) -> None:
        x11_name = find_library("X11")
        xtst_name = find_library("Xtst")
        if not x11_name or not xtst_name:
            raise RuntimeError("X11/XTest no estan disponibles para dirigir Gazebo.")
        self.x11 = ctypes.CDLL(x11_name)
        self.xtst = ctypes.CDLL(xtst_name)
        display_type = ctypes.c_void_p
        self.x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.x11.XOpenDisplay.restype = display_type
        self.x11.XFlush.argtypes = [display_type]
        self.x11.XCloseDisplay.argtypes = [display_type]
        self.xtst.XTestFakeMotionEvent.argtypes = [
            display_type,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_ulong,
        ]
        self.xtst.XTestFakeButtonEvent.argtypes = [
            display_type,
            ctypes.c_uint,
            ctypes.c_bool,
            ctypes.c_ulong,
        ]

    @staticmethod
    def _gazebo_geometry() -> tuple[int, int, int, int]:
        result = subprocess.run(
            ["wmctrl", "-lG"],
            check=True,
            text=True,
            stdout=subprocess.PIPE,
        )
        for line in result.stdout.splitlines():
            if line.rstrip().endswith(" Gazebo"):
                fields = line.split(maxsplit=7)
                return tuple(int(value) for value in fields[2:6])  # type: ignore[return-value]
        raise RuntimeError("No se encontro la ventana de Gazebo.")

    def _with_display(self, callback: Any) -> None:
        display = self.x11.XOpenDisplay(None)
        if not display:
            raise RuntimeError("No se pudo abrir el display X11.")
        try:
            callback(display)
            self.x11.XFlush(display)
        finally:
            self.x11.XCloseDisplay(display)

    def zoom(self, steps: int) -> None:
        """Positive steps zoom in; negative steps zoom out."""

        if steps == 0:
            return
        subprocess.run(["wmctrl", "-a", "Gazebo"], check=False)
        time.sleep(0.25)
        x, y, width, height = self._gazebo_geometry()
        center_x = x + width // 2
        center_y = y + height // 2
        button = 5 if steps > 0 else 4

        def apply(display: ctypes.c_void_p) -> None:
            self.xtst.XTestFakeMotionEvent(display, -1, center_x, center_y, 0)
            for _ in range(abs(steps)):
                self.xtst.XTestFakeButtonEvent(display, button, True, 0)
                self.xtst.XTestFakeButtonEvent(display, button, False, 0)
                self.x11.XFlush(display)
                time.sleep(0.06)

        self._with_display(apply)

    def orbit(self, dx: int, dy: int = 0) -> None:
        subprocess.run(["wmctrl", "-a", "Gazebo"], check=False)
        time.sleep(0.25)
        x, y, width, height = self._gazebo_geometry()
        start_x = x + width // 2
        start_y = y + height // 2
        segments = max(8, min(24, max(abs(dx), abs(dy)) // 18 or 8))

        def apply(display: ctypes.c_void_p) -> None:
            self.xtst.XTestFakeMotionEvent(display, -1, start_x, start_y, 0)
            self.xtst.XTestFakeButtonEvent(display, 1, True, 0)
            for index in range(1, segments + 1):
                next_x = start_x + round(dx * index / segments)
                next_y = start_y + round(dy * index / segments)
                self.xtst.XTestFakeMotionEvent(display, -1, next_x, next_y, 0)
                self.x11.XFlush(display)
                time.sleep(0.025)
            self.xtst.XTestFakeButtonEvent(display, 1, False, 0)

        self._with_display(apply)


class MasterTakeDirector:
    def __init__(self, client: ObsClient, output_root: Path) -> None:
        self.client = client
        self.output_root = output_root
        self.started_monotonic = time.monotonic()
        self.cues: list[dict[str, Any]] = []
        self.warnings: list[str] = []
        self.recording = False
        self.original_mic_muted: bool | None = None
        try:
            self.camera: X11CameraController | None = X11CameraController()
        except RuntimeError as exc:
            self.camera = None
            self.warnings.append(str(exc))

    def elapsed(self) -> float:
        return round(time.monotonic() - self.started_monotonic, 3)

    def _write_progress(self, status: str, **extra: Any) -> None:
        payload = {
            "schema": "tfg.video.master_take_progress.v1",
            "status": status,
            "elapsed_seconds": self.elapsed(),
            "last_cue": self.cues[-1] if self.cues else None,
            "cue_count": len(self.cues),
            "warnings": self.warnings,
            **extra,
        }
        PROGRESS_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = PROGRESS_PATH.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, PROGRESS_PATH)

    def cue(self, kind: str, **detail: Any) -> None:
        entry = {"at_seconds": self.elapsed(), "kind": kind, **detail}
        self.cues.append(entry)
        self._write_progress("recording")
        rendered = " ".join(f"{key}={value}" for key, value in detail.items())
        print(f"[{entry['at_seconds']:7.2f}s] {kind} {rendered}", flush=True)

    async def scene(self, name: str) -> None:
        await self.client.request("SetCurrentProgramScene", {"sceneName": name})
        self.cue("scene", scene=name)

    async def beats(self, beats: list[SceneBeat]) -> None:
        for beat in beats:
            await self.scene(beat.scene)
            await asyncio.sleep(beat.seconds)

    async def _health(self) -> dict[str, Any]:
        return await asyncio.to_thread(_http_json, GATEWAY_HEALTH_URL)

    async def _submit_command(self, text: str) -> dict[str, Any]:
        return await asyncio.to_thread(
            _http_json,
            TEXT_COMMAND_URL,
            method="POST",
            payload={
                "text": text,
                "auto_confirm": True,
                "source": "text",
                "allow_preempt": False,
            },
            timeout=12.0,
        )

    async def _submit_dialogue(self, text: str, session_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(
            _http_json,
            DIALOGUE_TURN_URL,
            method="POST",
            payload={
                "text": text,
                "session_id": session_id,
                "source": "video_director",
            },
            timeout=20.0,
        )

    async def _wait_terminal(
        self,
        *,
        action: str,
        baseline_updated_at: str,
        timeout: float,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        latest: dict[str, Any] = {}
        while time.monotonic() < deadline:
            health = await self._health()
            state = health.get("runtime_action_state")
            if isinstance(state, dict):
                latest = state
                if (
                    str(state.get("action") or "") == action
                    and str(state.get("updated_at") or "") != baseline_updated_at
                    and str(state.get("phase") or "") in TERMINAL_PHASES
                ):
                    return state
            await asyncio.sleep(0.5)
        return {
            "action": action,
            "phase": "timeout",
            "public_message": "La accion no alcanzo estado terminal dentro del tiempo de toma.",
            "last_state": latest,
        }

    async def _priority_stop(self) -> None:
        try:
            await asyncio.to_thread(
                _http_json,
                TEXT_COMMAND_URL,
                method="POST",
                payload={
                    "text": "robot para",
                    "auto_confirm": True,
                    "source": "text",
                    "allow_preempt": True,
                },
                timeout=8.0,
            )
            self.cue("watchdog_stop")
            await asyncio.sleep(3.0)
        except RuntimeError as exc:
            self.warnings.append(f"No se pudo confirmar stop de watchdog: {exc}")

    async def command(
        self,
        text: str,
        beats: list[SceneBeat],
        *,
        timeout: float,
    ) -> bool:
        baseline = await self._health()
        baseline_state = baseline.get("runtime_action_state")
        baseline_updated_at = (
            str(baseline_state.get("updated_at") or "")
            if isinstance(baseline_state, dict)
            else ""
        )
        self.cue("utterance", text=text)
        response = await self._submit_command(text)
        command = (
            response.get("command") if isinstance(response.get("command"), dict) else {}
        )
        outcome = (
            response.get("outcome") if isinstance(response.get("outcome"), dict) else {}
        )
        action = str(command.get("action") or "unknown")
        accepted = bool(outcome.get("accepted"))
        self.cue("admission", text=text, action=action, accepted=accepted)

        timeline = asyncio.create_task(self.beats(beats))
        if not accepted or action == "unknown":
            await timeline
            self.warnings.append(f"Orden omitida por admision: {text}")
            return False

        terminal = await self._wait_terminal(
            action=action,
            baseline_updated_at=baseline_updated_at,
            timeout=timeout,
        )
        await timeline
        phase = str(terminal.get("phase") or "unknown")
        self.cue(
            "terminal",
            text=text,
            action=action,
            phase=phase,
            message=str(terminal.get("public_message") or ""),
        )
        if phase == "timeout":
            self.warnings.append(f"Timeout en {text}")
            await self._priority_stop()
        return phase == "completed"

    async def dialogue(
        self,
        text: str,
        beats: list[SceneBeat],
        *,
        timeout: float = 30.0,
        session_id: str = "video-production",
    ) -> bool:
        """Record a natural dialogue turn and wait only if it dispatches ROS work."""

        baseline = await self._health()
        baseline_state = baseline.get("runtime_action_state")
        baseline_updated_at = (
            str(baseline_state.get("updated_at") or "")
            if isinstance(baseline_state, dict)
            else ""
        )
        self.cue("dialogue_turn", text=text, session_id=session_id)
        response = await self._submit_dialogue(text, session_id)
        auto_execution = (
            response.get("auto_execution")
            if isinstance(response.get("auto_execution"), dict)
            else {}
        )
        dispatched = bool(auto_execution.get("dispatched"))
        blocked = bool(response.get("blocked"))
        spoken_response = str(response.get("spoken_response") or "")
        graph_node = str(response.get("graph_node") or "")
        self.cue(
            "dialogue_response",
            text=text,
            graph_node=graph_node,
            blocked=blocked,
            dispatched=dispatched,
            message=spoken_response,
        )

        timeline = asyncio.create_task(self.beats(beats))
        if not dispatched:
            await timeline
            if blocked:
                self.warnings.append(f"Turno conversacional bloqueado: {text}")
            return not blocked

        automatic = (
            auto_execution.get("execution")
            if isinstance(auto_execution.get("execution"), dict)
            else {}
        )
        execution = (
            automatic.get("execution")
            if isinstance(automatic.get("execution"), dict)
            else {}
        )
        command = (
            execution.get("command")
            if isinstance(execution.get("command"), dict)
            else {}
        )
        action = str(command.get("action") or "")
        if not action:
            await timeline
            self.warnings.append(f"Dialogo despacho sin accion correlacionable: {text}")
            return False

        terminal = await self._wait_terminal(
            action=action,
            baseline_updated_at=baseline_updated_at,
            timeout=timeout,
        )
        await timeline
        phase = str(terminal.get("phase") or "unknown")
        self.cue(
            "terminal",
            text=text,
            action=action,
            phase=phase,
            message=str(terminal.get("public_message") or ""),
        )
        if phase == "timeout":
            self.warnings.append(f"Timeout en dialogo: {text}")
            await self._priority_stop()
        return phase == "completed"

    async def camera_follow(self, model: str = "tfg_go2_d1_visual") -> None:
        result = await asyncio.to_thread(
            subprocess.run,
            ["gz", "camera", "-c", "gzclient_camera", "-f", model],
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        if result.returncode != 0:
            self.warnings.append(f"Gazebo follow fallo: {result.stdout.strip()}")
        else:
            self.cue("camera_follow", model=model)
        await asyncio.sleep(1.0)

    async def camera_zoom(self, steps: int) -> None:
        if self.camera is None:
            return
        try:
            await asyncio.to_thread(self.camera.zoom, steps)
            self.cue("camera_zoom", steps=steps)
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            self.warnings.append(f"Zoom Gazebo omitido: {exc}")
        await asyncio.sleep(0.7)

    async def camera_orbit(self, dx: int, dy: int = 0) -> None:
        if self.camera is None:
            return
        try:
            await asyncio.to_thread(self.camera.orbit, dx, dy)
            self.cue("camera_orbit", dx=dx, dy=dy)
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            self.warnings.append(f"Orbita Gazebo omitida: {exc}")
        await asyncio.sleep(0.7)

    async def start_recording(self) -> None:
        status = await self.client.request("GetRecordStatus")
        if status.get("outputActive"):
            raise RuntimeError(
                "OBS ya estaba grabando antes de iniciar la toma maestra."
            )
        mute = await self.client.request("GetInputMute", {"inputName": "Mic/Aux"})
        self.original_mic_muted = bool(mute.get("inputMuted"))
        await self.client.request(
            "SetInputMute", {"inputName": "Mic/Aux", "inputMuted": True}
        )
        await self.scene("00_TITULO")
        await self.client.request("StartRecord")
        self.recording = True
        self.started_monotonic = time.monotonic()
        self.cues.clear()
        self.cue("record_start")

    async def stop_recording(self) -> Path:
        if not self.recording:
            raise RuntimeError("La toma no estaba grabando.")
        response = await self.client.request("StopRecord")
        self.recording = False
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            status = await self.client.request("GetRecordStatus")
            if not status.get("outputActive"):
                break
            await asyncio.sleep(0.25)
        else:
            raise RuntimeError("OBS no confirmo el cierre de la grabacion en 15 s.")
        output = Path(str(response.get("outputPath") or "")).expanduser().resolve()
        if not output.is_file():
            raise RuntimeError(f"OBS no devolvio un archivo de salida valido: {output}")
        self.cue("record_stop", source=str(output))
        return output

    async def restore_audio(self) -> None:
        if self.original_mic_muted is None:
            return
        await self.client.request(
            "SetInputMute",
            {"inputName": "Mic/Aux", "inputMuted": self.original_mic_muted},
            allow_failure=True,
        )

    async def perform(self) -> Path:
        await self.start_recording()
        try:
            await asyncio.sleep(2.0)
            await self.beats(
                [
                    SceneBeat("00_TITULO", 8.0),
                    SceneBeat("01_CONTROL_CENTER", 12.0),
                    SceneBeat("11_LIVE_METRICS", 10.0),
                    SceneBeat("05_ORBITAL_YOLO", 18.0),
                    SceneBeat("12_YOLO_DIAGNOSTICS", 12.0),
                    SceneBeat("13_TECH_QUAD", 10.0),
                ]
            )

            await self.command(
                "estado",
                [SceneBeat("01_CONTROL_CENTER", 10.0)],
                timeout=15.0,
            )

            await self.camera_follow()
            await self.camera_zoom(4)
            await self.command(
                "avanza medio metro",
                [
                    SceneBeat("01_CONTROL_CENTER", 4.0),
                    SceneBeat("07_GAZEBO_RVIZ", 8.0),
                    SceneBeat("06_GAZEBO_FULL", 7.0),
                ],
                timeout=30.0,
            )
            await self.camera_orbit(220, -25)
            await self.command(
                "gira 90 grados a la izquierda",
                [
                    SceneBeat("01_CONTROL_CENTER", 4.0),
                    SceneBeat("06_GAZEBO_FULL", 10.0),
                    SceneBeat("07_GAZEBO_RVIZ", 5.0),
                ],
                timeout=30.0,
            )
            await self.command(
                "vuelve a casa",
                [
                    SceneBeat("01_CONTROL_CENTER", 4.0),
                    SceneBeat("07_GAZEBO_RVIZ", 10.0),
                    SceneBeat("08_RVIZ_SAFETY", 8.0),
                    SceneBeat("06_GAZEBO_FULL", 6.0),
                ],
                timeout=55.0,
            )

            bottle_reached = await self.command(
                "acercate a la botella verde",
                [
                    SceneBeat("01_CONTROL_CENTER", 5.0),
                    SceneBeat("07_GAZEBO_RVIZ", 9.0),
                    SceneBeat("06_GAZEBO_FULL", 8.0),
                ],
                timeout=50.0,
            )
            if bottle_reached:
                await self.command(
                    "saca una foto de la botella verde",
                    [
                        SceneBeat("01_CONTROL_CENTER", 4.0),
                        SceneBeat("09_FRONT_CAMERA", 12.0),
                    ],
                    timeout=20.0,
                )
                grasped = await self.command(
                    "coge la botella verde",
                    [
                        SceneBeat("01_CONTROL_CENTER", 4.0),
                        SceneBeat("06_GAZEBO_FULL", 12.0),
                    ],
                    timeout=35.0,
                )
                if grasped:
                    await self.camera_orbit(-300, 20)
                    await self.command(
                        "deja la botella verde",
                        [
                            SceneBeat("01_CONTROL_CENTER", 4.0),
                            SceneBeat("06_GAZEBO_FULL", 10.0),
                        ],
                        timeout=25.0,
                    )

            ball_reached = await self.command(
                "acercate a la pelota naranja",
                [
                    SceneBeat("01_CONTROL_CENTER", 4.0),
                    SceneBeat("07_GAZEBO_RVIZ", 10.0),
                    SceneBeat("06_GAZEBO_FULL", 8.0),
                ],
                timeout=55.0,
            )
            if ball_reached:
                await self.camera_zoom(3)
                await self.command(
                    "empuja la pelota naranja",
                    [
                        SceneBeat("01_CONTROL_CENTER", 4.0),
                        SceneBeat("06_GAZEBO_FULL", 14.0),
                        SceneBeat("07_GAZEBO_RVIZ", 6.0),
                    ],
                    timeout=35.0,
                )

            await self.camera_zoom(-4)
            await self.beats(
                [
                    SceneBeat("05_ORBITAL_YOLO", 14.0),
                    SceneBeat("11_LIVE_METRICS", 12.0),
                    SceneBeat("10_LIMITS", 14.0),
                    SceneBeat("13_TECH_QUAD", 12.0),
                    SceneBeat("00_TITULO", 10.0),
                ]
            )
            return await self.stop_recording()
        except BaseException:
            if self.recording:
                try:
                    await self.scene("99_EMERGENCY_SLATE")
                    await asyncio.sleep(3.0)
                    await self.stop_recording()
                except Exception as stop_exc:  # noqa: BLE001 - last-resort cleanup.
                    self.warnings.append(
                        f"No se pudo cerrar OBS tras el fallo: {stop_exc}"
                    )
            raise
        finally:
            await self.restore_audio()


def _validate_runtime() -> dict[str, Any]:
    state = _http_json(CONTROL_STATE_URL)
    if str(state.get("mode") or "").upper() != "SIMULATION":
        raise RuntimeError("La toma automatizada solo admite mode=SIMULATION.")
    if state.get("status") != "ready" or state.get("operation") != "running":
        raise RuntimeError("La simulacion no esta en running/ready.")
    if state.get("real_mode_armed") is True:
        raise RuntimeError("El modo real aparece armado; toma automatizada bloqueada.")
    return state


def _run_preflight() -> None:
    subprocess.run(
        [
            str(REPO_ROOT / "scripts" / "video_preflight.sh"),
            "--require-live-yolo",
            "--require-obs-live",
        ],
        cwd=REPO_ROOT,
        check=True,
    )


def _ffprobe(path: Path) -> dict[str, Any]:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration,size,bit_rate:stream=index,codec_name,codec_type,width,height,r_frame_rate,channels",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        text=True,
        stdout=subprocess.PIPE,
    )
    payload = json.loads(result.stdout)
    return payload if isinstance(payload, dict) else {}


def _export_take(
    source: Path,
    output_root: Path,
    cues: list[dict[str, Any]],
    warnings: list[str],
) -> dict[str, Any]:
    output_root.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    stem = f"TFG_GO2_D1_MASTER_AUTOMATIZADO_{timestamp}"
    mkv = output_root / f"{stem}.mkv"
    if source != mkv:
        source.replace(mkv)
    mp4 = output_root / f"{stem}.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "warning",
            "-i",
            str(mkv),
            "-map",
            "0",
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(mp4),
        ],
        check=True,
    )
    probe = _ffprobe(mp4)
    manifest = output_root / f"{stem}.json"
    manifest_payload = {
        "schema": "tfg.video.master_take.v1",
        "created_at": datetime.now().astimezone().isoformat(),
        "mkv": str(mkv),
        "mp4": str(mp4),
        "probe": probe,
        "warnings": warnings,
        "cues": cues,
    }
    manifest.write_text(
        json.dumps(manifest_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    cue_sheet = output_root / f"{stem}_CUES.md"
    rows = [
        "# TFG Go2-D1 - Cues De La Toma Automatizada",
        "",
        f"- Video MP4: `{mp4.name}`",
        f"- Original MKV: `{mkv.name}`",
        "- El microfono estuvo silenciado; el audio de sistema/TTS conserva su pista.",
        "",
        "| Tiempo | Evento | Detalle |",
        "|---:|---|---|",
    ]
    for cue in cues:
        seconds = float(cue.get("at_seconds") or 0.0)
        minute = int(seconds // 60)
        second = seconds - minute * 60
        detail = ", ".join(
            f"{key}: {value}"
            for key, value in cue.items()
            if key not in {"at_seconds", "kind"}
        ).replace("|", "/")
        rows.append(f"| {minute:02d}:{second:05.2f} | {cue.get('kind')} | {detail} |")
    if warnings:
        rows.extend(("", "## Advertencias", ""))
        rows.extend(f"- {warning}" for warning in warnings)
    cue_sheet.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return {
        "mkv": str(mkv),
        "mp4": str(mp4),
        "manifest": str(manifest),
        "cue_sheet": str(cue_sheet),
        "probe": probe,
        "warnings": warnings,
    }


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    state = await asyncio.to_thread(_validate_runtime)
    if not args.skip_preflight:
        await asyncio.to_thread(_run_preflight)
    output_root = Path(args.output_root).expanduser().resolve()
    password = _load_websocket_password()
    async with ObsClient(args.uri, password) as client:
        director = MasterTakeDirector(client, output_root)
        director._write_progress(
            "preparing", scenario=state.get("scenario"), output_root=str(output_root)
        )
        source = await director.perform()
    result = await asyncio.to_thread(
        _export_take,
        source,
        output_root,
        director.cues,
        director.warnings,
    )
    director._write_progress("complete", result=result)
    return result


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", default="ws://127.0.0.1:4455")
    parser.add_argument(
        "--output-root",
        default=str(Path.home() / "Videos" / "TFG_GO2_D1" / "master_takes"),
    )
    parser.add_argument("--skip-preflight", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    try:
        result = asyncio.run(_run(args))
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        PROGRESS_PATH.parent.mkdir(parents=True, exist_ok=True)
        PROGRESS_PATH.write_text(
            json.dumps(
                {
                    "schema": "tfg.video.master_take_progress.v1",
                    "status": "failed",
                    "error": str(exc),
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
