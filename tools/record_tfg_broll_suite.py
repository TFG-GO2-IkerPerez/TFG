#!/usr/bin/env python3
"""Record isolated OBS B-roll clips for the TFG simulation video."""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any, Awaitable, Callable

from configure_obs_production import ObsClient, _load_websocket_password
from record_tfg_master_take import (
    CONTROL_STATE_URL,
    REPO_ROOT,
    MasterTakeDirector,
    SceneBeat,
    _ffprobe,
    _http_json,
    _run_preflight,
)


START_SIMULATION_URL = "http://127.0.0.1:8010/api/control/start-simulation"
DASHBOARD_HEALTH_URL = "http://127.0.0.1:8765/health"
PROGRESS_PATH = REPO_ROOT / "var" / "video_production" / "broll_suite_progress.json"
Body = Callable[[MasterTakeDirector], Awaitable[None]]


def _write_progress(status: str, **extra: Any) -> None:
    payload = {
        "schema": "tfg.video.broll_suite_progress.v1",
        "status": status,
        "updated_at": datetime.now().astimezone().isoformat(),
        **extra,
    }
    PROGRESS_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = PROGRESS_PATH.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, PROGRESS_PATH)


def _wait_http(url: str, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            _http_json(url, timeout=2.0)
            return
        except RuntimeError as exc:
            last_error = exc
            time.sleep(1.0)
    raise RuntimeError(
        f"Servicio no disponible tras {timeout:.0f}s: {url}: {last_error}"
    )


def _restart_dashboard() -> None:
    result = subprocess.run(
        ["systemctl", "--user", "restart", "tfg-video-dashboard.service"],
        cwd=REPO_ROOT,
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    if result.returncode != 0:
        subprocess.run(
            [str(REPO_ROOT / "scripts" / "video_visualizers.sh"), "start"],
            cwd=REPO_ROOT,
            check=True,
        )
    _wait_http(DASHBOARD_HEALTH_URL, 30.0)


def _configure_obs() -> None:
    subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "configure_obs_production.py"),
            "configure",
        ],
        cwd=REPO_ROOT,
        check=True,
    )


def _restart_scenario(scenario: str) -> dict[str, Any]:
    _http_json(
        START_SIMULATION_URL,
        method="POST",
        payload={
            "scenario": scenario,
            "backend": "whisper",
            "visualizers": True,
            "rebuild_gateway": False,
            "force_stop_existing": True,
        },
        timeout=240.0,
    )
    deadline = time.monotonic() + 150.0
    state: dict[str, Any] = {}
    while time.monotonic() < deadline:
        state = _http_json(CONTROL_STATE_URL, timeout=4.0)
        if (
            state.get("mode") == "SIMULATION"
            and state.get("scenario") == scenario
            and state.get("status") == "ready"
            and state.get("operation") == "running"
            and state.get("real_mode_armed") is not True
        ):
            break
        time.sleep(1.0)
    else:
        raise RuntimeError(f"El escenario {scenario} no alcanzo running/ready: {state}")

    _restart_dashboard()
    _configure_obs()
    _run_preflight()
    return state


def _safe_label(label: str) -> str:
    normalized = "".join(
        character if character.isalnum() else "_" for character in label.upper()
    )
    return "_".join(part for part in normalized.split("_") if part)


def _wait_file_stable(path: Path, timeout: float = 10.0) -> None:
    """Wait until OBS has stopped changing the Matroska file after StopRecord."""

    deadline = time.monotonic() + timeout
    previous_size = -1
    stable_samples = 0
    while time.monotonic() < deadline:
        try:
            current_size = path.stat().st_size
        except OSError:
            current_size = -1
        if current_size > 0 and current_size == previous_size:
            stable_samples += 1
            if stable_samples >= 4:
                return
        else:
            stable_samples = 0
        previous_size = current_size
        time.sleep(0.5)
    raise RuntimeError(f"OBS no estabilizo el archivo de salida: {path}")


def _export_clip(
    source: Path,
    output_root: Path,
    *,
    label: str,
    scenario: str,
    cues: list[dict[str, Any]],
    warnings: list[str],
) -> dict[str, Any]:
    output_root.mkdir(parents=True, exist_ok=True)
    _wait_file_stable(source)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    stem = f"TFG_GO2_D1_BROLL_{_safe_label(label)}_{timestamp}"
    mkv = output_root / f"{stem}.mkv"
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
    manifest.write_text(
        json.dumps(
            {
                "schema": "tfg.video.broll_clip.v1",
                "created_at": datetime.now().astimezone().isoformat(),
                "label": label,
                "scenario": scenario,
                "mkv": str(mkv),
                "mp4": str(mp4),
                "probe": probe,
                "warnings": warnings,
                "cues": cues,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    cues_path = output_root / f"{stem}_CUES.md"
    rows = [
        f"# B-roll {label}",
        "",
        f"- Escenario: `{scenario}`",
        f"- MP4: `{mp4.name}`",
        f"- Original: `{mkv.name}`",
        "- Microfono silenciado; audio de sistema/TTS conservado.",
        "",
        "| Tiempo | Evento | Detalle |",
        "|---:|---|---|",
    ]
    for cue in cues:
        seconds = float(cue.get("at_seconds") or 0.0)
        detail = ", ".join(
            f"{key}: {value}"
            for key, value in cue.items()
            if key not in {"at_seconds", "kind"}
        ).replace("|", "/")
        rows.append(
            f"| {int(seconds // 60):02d}:{seconds % 60:05.2f} | "
            f"{cue.get('kind')} | {detail} |"
        )
    if warnings:
        rows.extend(("", "## Advertencias", ""))
        rows.extend(f"- {warning}" for warning in warnings)
    cues_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return {
        "label": label,
        "scenario": scenario,
        "mkv": str(mkv),
        "mp4": str(mp4),
        "manifest": str(manifest),
        "cue_sheet": str(cues_path),
        "probe": probe,
        "warnings": list(warnings),
    }


async def _capture_clip(
    client: ObsClient,
    output_root: Path,
    *,
    label: str,
    scenario: str,
    body: Body,
) -> dict[str, Any]:
    director = MasterTakeDirector(client, output_root)
    source: Path | None = None
    await director.start_recording()
    try:
        await asyncio.sleep(1.5)
        director.cue("clip", label=label, scenario=scenario)
        await body(director)
        source = await director.stop_recording()
    except BaseException as exc:
        director.warnings.append(f"Fallo de direccion: {exc}")
        if director.recording:
            try:
                await director.scene("99_EMERGENCY_SLATE")
                await asyncio.sleep(3.0)
                source = await director.stop_recording()
            except Exception as stop_exc:  # noqa: BLE001 - final OBS cleanup.
                director.warnings.append(f"No se pudo cerrar la grabacion: {stop_exc}")
        if source is None:
            raise
    finally:
        await director.restore_audio()
    return await asyncio.to_thread(
        _export_clip,
        source,
        output_root,
        label=label,
        scenario=scenario,
        cues=director.cues,
        warnings=director.warnings,
    )


async def _movement_body(director: MasterTakeDirector) -> None:
    await director.beats([SceneBeat("17_NAV_METRICS", 7.0)])
    await director.camera_follow()
    await director.camera_zoom(4)
    await director.command(
        "avanza medio metro",
        [
            SceneBeat("01_CONTROL_CENTER", 4.0),
            SceneBeat("17_NAV_METRICS", 9.0),
            SceneBeat("06_GAZEBO_FULL", 6.0),
        ],
        timeout=32.0,
    )
    await director.camera_orbit(210, -20)
    await director.command(
        "gira 90 grados a la derecha",
        [
            SceneBeat("01_CONTROL_CENTER", 4.0),
            SceneBeat("06_GAZEBO_FULL", 10.0),
            SceneBeat("07_GAZEBO_RVIZ", 5.0),
        ],
        timeout=32.0,
    )
    await director.command(
        "retrocede 20 centimetros",
        [SceneBeat("17_NAV_METRICS", 9.0), SceneBeat("06_GAZEBO_FULL", 6.0)],
        timeout=28.0,
    )
    await director.command(
        "vuelve a casa",
        [
            SceneBeat("01_CONTROL_CENTER", 4.0),
            SceneBeat("17_NAV_METRICS", 12.0),
            SceneBeat("08_RVIZ_SAFETY", 8.0),
            SceneBeat("06_GAZEBO_FULL", 6.0),
        ],
        timeout=60.0,
    )
    await director.beats(
        [SceneBeat("11_LIVE_METRICS", 8.0), SceneBeat("13_TECH_QUAD", 7.0)]
    )


def _push_body(*, close: bool) -> Body:
    async def body(director: MasterTakeDirector) -> None:
        await director.beats(
            [
                SceneBeat("14_CAMERA_COMPARE", 7.0),
                SceneBeat("16_YOLO_CLOSEUP" if close else "05_ORBITAL_YOLO", 7.0),
            ]
        )
        await director.camera_follow()
        await director.camera_zoom(4 if close else 2)
        reached = await director.command(
            "acercate a la pelota naranja",
            [
                SceneBeat("01_CONTROL_CENTER", 4.0),
                SceneBeat("17_NAV_METRICS", 10.0),
                SceneBeat("06_GAZEBO_FULL", 8.0),
            ],
            timeout=58.0,
        )
        if reached:
            await director.camera_orbit(-230 if close else 145, 10)
            await director.camera_zoom(3 if close else 1)
            await director.command(
                "empuja la pelota naranja",
                [
                    SceneBeat("01_CONTROL_CENTER", 4.0),
                    SceneBeat("06_GAZEBO_FULL", 15.0),
                    SceneBeat("17_NAV_METRICS", 7.0),
                ],
                timeout=40.0,
            )
        await director.beats(
            [SceneBeat("15_ORBITAL_CLOSEUP", 7.0), SceneBeat("11_LIVE_METRICS", 6.0)]
        )

    return body


async def _perception_body(director: MasterTakeDirector) -> None:
    await director.beats(
        [
            SceneBeat("14_CAMERA_COMPARE", 14.0),
            SceneBeat("05_ORBITAL_YOLO", 10.0),
            SceneBeat("15_ORBITAL_CLOSEUP", 12.0),
            SceneBeat("16_YOLO_CLOSEUP", 12.0),
            SceneBeat("09_FRONT_CAMERA", 10.0),
            SceneBeat("12_YOLO_DIAGNOSTICS", 10.0),
            SceneBeat("11_LIVE_METRICS", 10.0),
        ]
    )


async def _discovery_body(director: MasterTakeDirector) -> None:
    await director.beats([SceneBeat("14_CAMERA_COMPARE", 8.0)])
    await director.dialogue(
        "mira alrededor",
        [
            SceneBeat("01_CONTROL_CENTER", 6.0),
            SceneBeat("11_LIVE_METRICS", 8.0),
            SceneBeat("15_ORBITAL_CLOSEUP", 7.0),
        ],
        timeout=25.0,
    )
    await director.dialogue(
        "escanea el laboratorio",
        [
            SceneBeat("01_CONTROL_CENTER", 5.0),
            SceneBeat("15_ORBITAL_CLOSEUP", 10.0),
            SceneBeat("16_YOLO_CLOSEUP", 10.0),
            SceneBeat("11_LIVE_METRICS", 8.0),
        ],
        timeout=65.0,
    )
    await director.dialogue(
        "que puedes hacer ahora",
        [SceneBeat("01_CONTROL_CENTER", 7.0), SceneBeat("11_LIVE_METRICS", 8.0)],
        timeout=25.0,
    )
    await director.camera_follow()
    await director.camera_zoom(3)
    reached = await director.command(
        "acercate a la botella verde",
        [
            SceneBeat("01_CONTROL_CENTER", 4.0),
            SceneBeat("17_NAV_METRICS", 12.0),
            SceneBeat("06_GAZEBO_FULL", 8.0),
        ],
        timeout=60.0,
    )
    if reached:
        await director.command(
            "saca una foto de la botella verde",
            [SceneBeat("01_CONTROL_CENTER", 4.0), SceneBeat("09_FRONT_CAMERA", 12.0)],
            timeout=25.0,
        )
    await director.command(
        "vuelve a casa",
        [
            SceneBeat("01_CONTROL_CENTER", 4.0),
            SceneBeat("17_NAV_METRICS", 12.0),
            SceneBeat("06_GAZEBO_FULL", 7.0),
        ],
        timeout=65.0,
    )
    await director.beats(
        [SceneBeat("14_CAMERA_COMPARE", 9.0), SceneBeat("13_TECH_QUAD", 8.0)]
    )


async def _discovery_tour_body(director: MasterTakeDirector) -> None:
    """Record the complete finite discovery tour without a short video timeout."""

    await director.beats([SceneBeat("14_CAMERA_COMPARE", 8.0)])
    await director.dialogue(
        "mira alrededor",
        [
            SceneBeat("01_CONTROL_CENTER", 7.0),
            SceneBeat("15_ORBITAL_CLOSEUP", 8.0),
            SceneBeat("16_YOLO_CLOSEUP", 8.0),
        ],
        timeout=30.0,
        session_id="video-discovery-tour",
    )
    completed = await director.command(
        "robot, explora el laboratorio",
        [
            SceneBeat("01_CONTROL_CENTER", 6.0),
            SceneBeat("17_NAV_METRICS", 14.0),
            SceneBeat("06_GAZEBO_FULL", 15.0),
            SceneBeat("07_GAZEBO_RVIZ", 13.0),
            SceneBeat("15_ORBITAL_CLOSEUP", 12.0),
            SceneBeat("16_YOLO_CLOSEUP", 12.0),
            SceneBeat("11_LIVE_METRICS", 12.0),
            SceneBeat("06_GAZEBO_FULL", 16.0),
            SceneBeat("08_RVIZ_SAFETY", 14.0),
            SceneBeat("14_CAMERA_COMPARE", 13.0),
            SceneBeat("17_NAV_METRICS", 14.0),
            SceneBeat("06_GAZEBO_FULL", 16.0),
            SceneBeat("12_YOLO_DIAGNOSTICS", 12.0),
            SceneBeat("07_GAZEBO_RVIZ", 14.0),
            SceneBeat("13_TECH_QUAD", 12.0),
            SceneBeat("06_GAZEBO_FULL", 18.0),
            SceneBeat("11_LIVE_METRICS", 14.0),
            SceneBeat("14_CAMERA_COMPARE", 14.0),
        ],
        timeout=360.0,
    )
    if completed:
        await director.dialogue(
            "dime que has encontrado",
            [
                SceneBeat("01_CONTROL_CENTER", 10.0),
                SceneBeat("14_CAMERA_COMPARE", 10.0),
                SceneBeat("11_LIVE_METRICS", 8.0),
            ],
            timeout=30.0,
            session_id="video-discovery-tour",
        )
    await director.command(
        "vuelve a casa",
        [
            SceneBeat("01_CONTROL_CENTER", 5.0),
            SceneBeat("17_NAV_METRICS", 14.0),
            SceneBeat("08_RVIZ_SAFETY", 10.0),
            SceneBeat("06_GAZEBO_FULL", 10.0),
        ],
        timeout=80.0,
    )
    await director.beats(
        [SceneBeat("14_CAMERA_COMPARE", 10.0), SceneBeat("13_TECH_QUAD", 8.0)]
    )


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    output_root = Path(args.output_root).expanduser().resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    completed: list[dict[str, Any]] = []
    requested = args.clips or [
        "movement",
        "push_wide",
        "push_close",
        "perception",
        "discovery",
    ]
    definitions: dict[str, tuple[str, str, Body]] = {
        "movement": ("lab_office", "MOVIMIENTO_NAV2", _movement_body),
        "push_wide": ("lab_basic", "EMPUJE_PLANO_GENERAL", _push_body(close=False)),
        "push_close": ("lab_basic", "EMPUJE_PRIMER_PLANO", _push_body(close=True)),
        "perception": ("lab_discovery", "RGB_ORBITAL_YOLO_METRICAS", _perception_body),
        "discovery": ("lab_discovery", "DESCUBRIMIENTO_COMPLETO", _discovery_body),
        "discovery_tour": (
            "lab_discovery",
            "RECORRIDO_DESCUBRIMIENTO_INTEGRAL",
            _discovery_tour_body,
        ),
    }
    unknown = [name for name in requested if name not in definitions]
    if unknown:
        raise RuntimeError(f"Clips desconocidos: {', '.join(unknown)}")

    password = _load_websocket_password()
    current_scenario = ""
    for index, clip_name in enumerate(requested, start=1):
        scenario, label, body = definitions[clip_name]
        _write_progress(
            "preparing",
            clip=clip_name,
            clip_index=index,
            clip_total=len(requested),
            scenario=scenario,
            completed=completed,
        )
        if scenario != current_scenario or clip_name == "push_close":
            await asyncio.to_thread(_restart_scenario, scenario)
            current_scenario = scenario
        async with ObsClient(args.uri, password) as client:
            _write_progress(
                "recording",
                clip=clip_name,
                clip_index=index,
                clip_total=len(requested),
                scenario=scenario,
                completed=completed,
            )
            result = await _capture_clip(
                client,
                output_root,
                label=label,
                scenario=scenario,
                body=body,
            )
        completed.append(result)

    if args.restore_office and current_scenario != "lab_office":
        _write_progress("restoring", scenario="lab_office", completed=completed)
        await asyncio.to_thread(_restart_scenario, "lab_office")

    index_path = output_root / "TFG_GO2_D1_BROLL_SUITE_INDEX.md"
    rows = [
        "# TFG Go2-D1 - Indice De Tomas B-roll",
        "",
        "Clips 1440p60 independientes para montaje. Los MKV son originales y los MP4 son remux sin recodificacion.",
        "",
        "| Clip | Escenario | Duracion | Advertencias | Archivo |",
        "|---|---|---:|---:|---|",
    ]
    for item in completed:
        duration = float(item.get("probe", {}).get("format", {}).get("duration") or 0.0)
        rows.append(
            f"| {item['label']} | `{item['scenario']}` | {duration:.1f} s | "
            f"{len(item['warnings'])} | `{Path(item['mp4']).name}` |"
        )
    index_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    result = {"clips": completed, "index": str(index_path)}
    _write_progress("complete", result=result)
    return result


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", default="ws://127.0.0.1:4455")
    parser.add_argument(
        "--output-root",
        default=str(Path.home() / "Videos" / "TFG_GO2_D1" / "broll_takes"),
    )
    parser.add_argument(
        "--clips",
        nargs="+",
        choices=(
            "movement",
            "push_wide",
            "push_close",
            "perception",
            "discovery",
            "discovery_tour",
        ),
    )
    parser.add_argument(
        "--restore-office",
        action=argparse.BooleanOptionalAction,
        default=True,
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    try:
        result = asyncio.run(_run(args))
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        _write_progress("failed", error=str(exc))
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
