#!/usr/bin/env python3
"""Build and validate the reproducible OBS profile used by the TFG video."""

from __future__ import annotations

import argparse
import asyncio
import base64
import configparser
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time
from typing import Any

try:
    import websockets
except ImportError:  # Pure helpers remain importable in the project test venv.
    websockets = None


CANVAS_WIDTH = 2560
CANVAS_HEIGHT = 1440
FPS = 60
SCENE_COLLECTION = "Plan_Maestro_TFG"
PROFILE_NAME = "TFG_Production"
MANAGED_PREFIX = "TFG | "
SCENES = (
    "00_TITULO",
    "01_CONTROL_CENTER",
    "02_HRI_PIPELINE",
    "03_SEMANTIC_CANDIDATE",
    "04_GRAPH_TRANSITION",
    "05_ORBITAL_YOLO",
    "06_GAZEBO_FULL",
    "07_GAZEBO_RVIZ",
    "08_RVIZ_SAFETY",
    "09_FRONT_CAMERA",
    "10_LIMITS",
    "11_LIVE_METRICS",
    "12_YOLO_DIAGNOSTICS",
    "13_TECH_QUAD",
    "14_CAMERA_COMPARE",
    "15_ORBITAL_CLOSEUP",
    "16_YOLO_CLOSEUP",
    "17_NAV_METRICS",
    "99_EMERGENCY_SLATE",
)
BUILD_SCENE = "TFG_BUILD_HOLD"


class ObsRequestError(RuntimeError):
    pass


def obs_root() -> Path:
    return Path.home() / ".config" / "obs-studio"


def output_root() -> Path:
    return Path.home() / "Videos" / "TFG_GO2_D1"


def _config_parser() -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    return parser


def _write_ini(parser: configparser.ConfigParser, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        parser.write(handle, space_around_delimiters=False)
    temporary.replace(path)


def _set_ini(
    parser: configparser.ConfigParser,
    section: str,
    values: dict[str, str],
) -> None:
    if not parser.has_section(section):
        parser.add_section(section)
    for key, value in values.items():
        parser.set(section, key, value)


def _backup_obs_config() -> Path:
    source = obs_root()
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    destination = source / "backups" / f"before_tfg_production_{stamp}"
    destination.mkdir(parents=True, exist_ok=False)
    for relative in (
        Path("global.ini"),
        Path("basic/scenes") / f"{SCENE_COLLECTION}.json",
        Path("basic/profiles/Untitled/basic.ini"),
        Path("plugin_config/obs-websocket/config.json"),
    ):
        candidate = source / relative
        if candidate.is_file():
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(candidate, target)
    return destination


def bootstrap_profile() -> dict[str, str]:
    """Create the production profile while preserving private websocket auth."""

    root = obs_root()
    root.mkdir(parents=True, exist_ok=True)
    backup = _backup_obs_config()
    destination = root / "basic" / "profiles" / PROFILE_NAME
    destination.mkdir(parents=True, exist_ok=True)
    source_ini = root / "basic" / "profiles" / "Untitled" / "basic.ini"
    destination_ini = destination / "basic.ini"
    parser = _config_parser()
    if source_ini.is_file():
        parser.read(source_ini, encoding="utf-8")
    elif destination_ini.is_file():
        parser.read(destination_ini, encoding="utf-8")

    recordings = output_root()
    recordings.mkdir(parents=True, exist_ok=True)
    _set_ini(parser, "General", {"Name": PROFILE_NAME})
    _set_ini(
        parser,
        "Output",
        {
            "Mode": "Advanced",
            "FilenameFormatting": "TFG_%CCYY-%MM-%DD_%hh-%mm-%ss",
            "DelayEnable": "false",
            "Reconnect": "true",
        },
    )
    _set_ini(
        parser,
        "AdvOut",
        {
            "RecType": "Standard",
            "RecFilePath": str(recordings),
            "RecFormat2": "mkv",
            "RecUseRescale": "false",
            "RecTracks": "7",
            "RecEncoder": "ffmpeg_nvenc",
            "RecAudioEncoder": "libfdk_aac",
            "AudioEncoder": "libfdk_aac",
            "Track1Bitrate": "320",
            "Track2Bitrate": "256",
            "Track3Bitrate": "256",
            "Track1Name": "Mezcla de respaldo",
            "Track2Name": "Microfono del operador",
            "Track3Name": "Sistema y voz del robot",
            "RecRB": "false",
        },
    )
    _set_ini(
        parser,
        "Video",
        {
            "BaseCX": str(CANVAS_WIDTH),
            "BaseCY": str(CANVAS_HEIGHT),
            "OutputCX": str(CANVAS_WIDTH),
            "OutputCY": str(CANVAS_HEIGHT),
            "FPSType": "0",
            "FPSCommon": str(FPS),
            "ScaleType": "lanczos",
            "ColorFormat": "NV12",
            "ColorSpace": "709",
            "ColorRange": "Partial",
        },
    )
    _set_ini(
        parser,
        "Audio",
        {
            "MonitoringDeviceId": "default",
            "MonitoringDeviceName": "Default",
            "SampleRate": "48000",
            "ChannelSetup": "Stereo",
        },
    )
    _write_ini(parser, destination_ini)

    encoder_settings = {
        "rate_control": "CQP",
        "bitrate": 0,
        "cqp": 20,
        "keyint_sec": 2,
        "preset": "p5",
        "tuning": "hq",
        "multipass": "qres",
        "profile": "high",
        "lookahead": False,
        "psycho_aq": True,
        "gpu": 0,
        "bf": 2,
    }
    (destination / "recordEncoder.json").write_text(
        json.dumps(encoder_settings, indent=2) + "\n",
        encoding="utf-8",
    )

    websocket_path = root / "plugin_config" / "obs-websocket" / "config.json"
    websocket_path.parent.mkdir(parents=True, exist_ok=True)
    websocket_config: dict[str, Any] = {}
    if websocket_path.is_file():
        try:
            websocket_config = json.loads(websocket_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            websocket_config = {}
    websocket_config.update(
        {
            "alerts_enabled": False,
            "auth_required": True,
            "first_load": False,
            "server_enabled": True,
            "server_port": 4455,
        }
    )
    password = websocket_config.get("server_password")
    if not isinstance(password, str) or len(password) < 24:
        websocket_config["server_password"] = secrets.token_urlsafe(32)
    websocket_path.write_text(
        json.dumps(websocket_config, indent=4) + "\n",
        encoding="utf-8",
    )
    os.chmod(websocket_path, 0o600)

    global_path = root / "global.ini"
    global_parser = _config_parser()
    if global_path.is_file():
        global_parser.read(global_path, encoding="utf-8")
    _set_ini(
        global_parser,
        "Basic",
        {
            "Profile": PROFILE_NAME,
            "ProfileDir": PROFILE_NAME,
            "SceneCollection": SCENE_COLLECTION,
            "SceneCollectionFile": SCENE_COLLECTION,
        },
    )
    _set_ini(global_parser, "BasicWindow", {"ConfirmOnExit": "false"})
    _write_ini(global_parser, global_path)
    return {
        "backup": str(backup),
        "profile": str(destination),
        "recordings": str(recordings),
        "client_endpoint": "ws://127.0.0.1:4455",
        "authentication": "enabled",
    }


def _load_websocket_password() -> str:
    path = obs_root() / "plugin_config" / "obs-websocket" / "config.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"No se pudo leer la configuracion privada de OBS: {exc}"
        ) from exc
    password = payload.get("server_password")
    if not isinstance(password, str) or not password:
        raise RuntimeError("OBS WebSocket no tiene una clave local configurada.")
    return password


class ObsClient:
    def __init__(self, uri: str, password: str) -> None:
        self.uri = uri
        self.password = password
        self.socket: Any = None
        self.request_counter = 0

    async def __aenter__(self) -> "ObsClient":
        if websockets is None:
            raise RuntimeError(
                "Falta el paquete websockets en el interprete usado para controlar OBS."
            )
        self.socket = await websockets.connect(
            self.uri,
            open_timeout=5,
            close_timeout=2,
            max_size=16 * 1024 * 1024,
        )
        hello = json.loads(await asyncio.wait_for(self.socket.recv(), timeout=5))
        if hello.get("op") != 0:
            raise RuntimeError("OBS WebSocket no envio el saludo esperado.")
        identify: dict[str, Any] = {
            "rpcVersion": int(hello.get("d", {}).get("rpcVersion", 1)),
            "eventSubscriptions": 0,
        }
        authentication = hello.get("d", {}).get("authentication")
        if authentication:
            salt = str(authentication["salt"])
            challenge = str(authentication["challenge"])
            secret = base64.b64encode(
                hashlib.sha256((self.password + salt).encode()).digest()
            ).decode()
            identify["authentication"] = base64.b64encode(
                hashlib.sha256((secret + challenge).encode()).digest()
            ).decode()
        await self.socket.send(json.dumps({"op": 1, "d": identify}))
        identified = json.loads(await asyncio.wait_for(self.socket.recv(), timeout=5))
        if identified.get("op") != 2:
            raise RuntimeError("OBS WebSocket rechazo la autenticacion local.")
        return self

    async def __aexit__(self, *_args: Any) -> None:
        if self.socket is not None:
            await self.socket.close()

    async def request(
        self,
        request_type: str,
        request_data: dict[str, Any] | None = None,
        *,
        allow_failure: bool = False,
    ) -> dict[str, Any]:
        self.request_counter += 1
        request_id = f"tfg-{self.request_counter:04d}"
        payload = {
            "op": 6,
            "d": {
                "requestType": request_type,
                "requestId": request_id,
            },
        }
        if request_data is not None:
            payload["d"]["requestData"] = request_data
        await self.socket.send(json.dumps(payload))
        while True:
            raw = json.loads(await asyncio.wait_for(self.socket.recv(), timeout=10))
            if raw.get("op") != 7:
                continue
            response = raw.get("d", {})
            if response.get("requestId") != request_id:
                continue
            status = response.get("requestStatus", {})
            if not status.get("result", False) and not allow_failure:
                comment = status.get("comment") or "sin detalle"
                code = status.get("code")
                raise ObsRequestError(
                    f"{request_type} fallo (codigo {code}): {comment}"
                )
            return response.get("responseData") or {}


@dataclass(frozen=True)
class Window:
    window_id: int
    class_name: str
    title: str

    @property
    def application(self) -> str:
        return self.class_name.split(".")[-1]

    @property
    def capture_window(self) -> str:
        return f"{self.window_id}\n{self.title}\n{self.application}"


def discover_windows() -> list[Window]:
    try:
        output = subprocess.check_output(
            ["wmctrl", "-lxG"],
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(
            f"No se pudieron inventariar las ventanas X11: {exc}"
        ) from exc
    windows: list[Window] = []
    for line in output.splitlines():
        fields = line.split(None, 8)
        if len(fields) < 9:
            continue
        try:
            window_id = int(fields[0], 16)
        except ValueError:
            continue
        windows.append(
            Window(
                window_id=window_id,
                class_name=fields[6],
                title=fields[8],
            )
        )
    return windows


def select_window(
    windows: list[Window],
    *,
    class_fragment: str | None = None,
    title_fragment: str | None = None,
) -> Window | None:
    candidates = windows
    if class_fragment:
        class_lower = class_fragment.lower()
        candidates = [
            window for window in candidates if class_lower in window.class_name.lower()
        ]
    if title_fragment:
        title_lower = title_fragment.lower()
        candidates = [
            window for window in candidates if title_lower in window.title.lower()
        ]
    if not candidates:
        return None
    return max(candidates, key=lambda window: window.window_id)


def _browser_settings(
    url: str, width: int = 2560, height: int = 1440
) -> dict[str, Any]:
    return {
        "url": url,
        "width": width,
        "height": height,
        "fps": 30,
        "reroute_audio": False,
        "restart_when_active": False,
        "shutdown": True,
        "css": "body { overflow: hidden; margin: 0; }",
    }


def _window_settings(window: Window) -> dict[str, Any]:
    return {
        "capture_window": window.capture_window,
        "show_cursor": False,
    }


@dataclass(frozen=True)
class Placement:
    source: str
    x: int
    y: int
    width: int
    height: int
    bounds_type: str = "OBS_BOUNDS_SCALE_INNER"


def _scene_layouts(safety_source: str) -> dict[str, list[Placement]]:
    full = (0, 0, CANVAS_WIDTH, CANVAS_HEIGHT)
    return {
        "00_TITULO": [Placement(f"{MANAGED_PREFIX}Titulo", *full)],
        "01_CONTROL_CENTER": [Placement(f"{MANAGED_PREFIX}Control Center", *full)],
        "02_HRI_PIPELINE": [Placement(f"{MANAGED_PREFIX}Control Center", *full)],
        "03_SEMANTIC_CANDIDATE": [
            Placement(f"{MANAGED_PREFIX}Control Center", *full),
        ],
        "04_GRAPH_TRANSITION": [Placement(f"{MANAGED_PREFIX}Control Center", *full)],
        "05_ORBITAL_YOLO": [
            Placement(f"{MANAGED_PREFIX}YOLO Anotado", 0, 0, 1920, 1440),
            Placement(f"{MANAGED_PREFIX}Camara Orbital", 1920, 0, 640, 480),
            Placement(f"{MANAGED_PREFIX}Metricas Compactas", 1920, 480, 640, 960),
        ],
        "06_GAZEBO_FULL": [
            Placement(
                f"{MANAGED_PREFIX}Gazebo",
                *full,
                bounds_type="OBS_BOUNDS_SCALE_OUTER",
            )
        ],
        "07_GAZEBO_RVIZ": [
            Placement(
                f"{MANAGED_PREFIX}Gazebo",
                *full,
                bounds_type="OBS_BOUNDS_SCALE_OUTER",
            ),
            Placement(f"{MANAGED_PREFIX}RViz Navegacion", 1510, 55, 1000, 630),
        ],
        "08_RVIZ_SAFETY": [Placement(safety_source, *full)],
        "09_FRONT_CAMERA": [
            Placement(f"{MANAGED_PREFIX}Camara Frontal", *full),
            Placement(f"{MANAGED_PREFIX}Gazebo", 1770, 930, 740, 460),
        ],
        "10_LIMITS": [Placement(f"{MANAGED_PREFIX}Limites", *full)],
        "11_LIVE_METRICS": [Placement(f"{MANAGED_PREFIX}Metricas", *full)],
        "12_YOLO_DIAGNOSTICS": [
            Placement(f"{MANAGED_PREFIX}YOLO Anotado", 0, 0, 1920, 1440),
            Placement(f"{MANAGED_PREFIX}Metricas Compactas", 1920, 0, 640, 1440),
        ],
        "13_TECH_QUAD": [
            Placement(f"{MANAGED_PREFIX}Control Center", 0, 0, 1280, 720),
            Placement(f"{MANAGED_PREFIX}Gazebo", 1280, 0, 1280, 720),
            Placement(f"{MANAGED_PREFIX}RViz Navegacion", 0, 720, 1280, 720),
            Placement(f"{MANAGED_PREFIX}YOLO Anotado", 1280, 720, 1280, 720),
        ],
        "14_CAMERA_COMPARE": [
            Placement(f"{MANAGED_PREFIX}Camara Orbital", 0, 0, 1280, 720),
            Placement(f"{MANAGED_PREFIX}YOLO Anotado", 1280, 0, 1280, 720),
            Placement(f"{MANAGED_PREFIX}Camara Frontal", 0, 720, 1280, 720),
            Placement(f"{MANAGED_PREFIX}Metricas", 1280, 720, 1280, 720),
        ],
        "15_ORBITAL_CLOSEUP": [
            Placement(f"{MANAGED_PREFIX}Camara Orbital Cerca", 0, 0, 1920, 1440),
            Placement(f"{MANAGED_PREFIX}Camara Orbital", 1920, 0, 640, 480),
            Placement(f"{MANAGED_PREFIX}Metricas Compactas", 1920, 480, 640, 960),
        ],
        "16_YOLO_CLOSEUP": [
            Placement(f"{MANAGED_PREFIX}YOLO Cerca", 0, 0, 1920, 1440),
            Placement(f"{MANAGED_PREFIX}Camara Orbital", 1920, 0, 640, 480),
            Placement(f"{MANAGED_PREFIX}Metricas Compactas", 1920, 480, 640, 960),
        ],
        "17_NAV_METRICS": [
            Placement(
                f"{MANAGED_PREFIX}Gazebo",
                0,
                0,
                1720,
                1440,
                bounds_type="OBS_BOUNDS_SCALE_OUTER",
            ),
            Placement(f"{MANAGED_PREFIX}RViz Navegacion", 1720, 0, 840, 720),
            Placement(f"{MANAGED_PREFIX}Metricas Compactas", 1720, 720, 840, 720),
        ],
        "99_EMERGENCY_SLATE": [Placement(f"{MANAGED_PREFIX}Emergencia", *full)],
    }


async def _remove_existing_managed(client: ObsClient) -> str:
    scenes = await client.request("GetSceneList")
    scene_names = {
        str(scene["sceneName"])
        for scene in scenes.get("scenes", [])
        if isinstance(scene, dict) and scene.get("sceneName")
    }
    build_scene = f"{BUILD_SCENE}_{int(time.time() * 1000)}"
    await client.request("CreateScene", {"sceneName": build_scene})
    await client.request("SetCurrentProgramScene", {"sceneName": build_scene})
    for name in sorted(scene_names):
        if name in SCENES or name.startswith(BUILD_SCENE):
            await client.request(
                "RemoveScene",
                {"sceneName": name},
                allow_failure=True,
            )

    inputs = await client.request("GetInputList")
    legacy = {
        "Control Center Window",
        "Gazebo Window",
        "RViz Window",
        "Desktop Audio 2",
        "Mic/Aux 2",
    }
    for item in inputs.get("inputs", []):
        if not isinstance(item, dict):
            continue
        name = str(item.get("inputName", ""))
        if name.startswith(MANAGED_PREFIX) or name in legacy:
            await client.request(
                "RemoveInput",
                {"inputName": name},
                allow_failure=True,
            )
    # OBS destroys scene sources on its UI thread. Recreating the same scene
    # names in the same event-loop tick can otherwise return code 601 even
    # though GetSceneList already stopped reporting the removed scene.
    await asyncio.sleep(0.75)
    return build_scene


async def _configure_audio(client: ObsClient) -> dict[str, bool]:
    inputs = await client.request("GetInputList")
    names = {
        str(item.get("inputName"))
        for item in inputs.get("inputs", [])
        if isinstance(item, dict)
    }
    result = {"desktop": False, "microphone": False}
    if "Desktop Audio" in names:
        await client.request(
            "SetInputAudioTracks",
            {
                "inputName": "Desktop Audio",
                "inputAudioTracks": {
                    "1": True,
                    "2": False,
                    "3": True,
                    "4": False,
                    "5": False,
                    "6": False,
                },
            },
        )
        result["desktop"] = True
    if "Mic/Aux" in names:
        await client.request(
            "SetInputAudioTracks",
            {
                "inputName": "Mic/Aux",
                "inputAudioTracks": {
                    "1": True,
                    "2": True,
                    "3": False,
                    "4": False,
                    "5": False,
                    "6": False,
                },
            },
        )
        result["microphone"] = True
    return result


async def _add_source(
    client: ObsClient,
    scene: str,
    placement: Placement,
    source_specs: dict[str, tuple[str, dict[str, Any]]],
    created: set[str],
) -> None:
    kind, settings = source_specs[placement.source]
    if placement.source not in created:
        response = await client.request(
            "CreateInput",
            {
                "sceneName": scene,
                "inputName": placement.source,
                "inputKind": kind,
                "inputSettings": settings,
                "sceneItemEnabled": True,
            },
        )
        created.add(placement.source)
    else:
        response = await client.request(
            "CreateSceneItem",
            {
                "sceneName": scene,
                "sourceName": placement.source,
                "sceneItemEnabled": True,
            },
        )
    item_id = int(response["sceneItemId"])
    await client.request(
        "SetSceneItemTransform",
        {
            "sceneName": scene,
            "sceneItemId": item_id,
            "sceneItemTransform": {
                "positionX": float(placement.x),
                "positionY": float(placement.y),
                "rotation": 0.0,
                "alignment": 5,
                "boundsType": placement.bounds_type,
                "boundsAlignment": 0,
                "boundsWidth": float(placement.width),
                "boundsHeight": float(placement.height),
            },
        },
    )
    await client.request(
        "SetSceneItemLocked",
        {
            "sceneName": scene,
            "sceneItemId": item_id,
            "sceneItemLocked": True,
        },
    )


async def configure_collection(client: ObsClient) -> dict[str, Any]:
    record = await client.request("GetRecordStatus")
    if record.get("outputActive"):
        raise RuntimeError("OBS esta grabando; no se modifico la coleccion.")
    version = await client.request("GetVersion")
    kinds = set((await client.request("GetInputKindList")).get("inputKinds", []))
    required_kinds = {"browser_source", "xcomposite_input"}
    missing_kinds = sorted(required_kinds - kinds)
    if missing_kinds:
        raise RuntimeError(
            "OBS no expone las fuentes requeridas: " + ", ".join(missing_kinds)
        )

    windows = discover_windows()
    gazebo = select_window(windows, class_fragment="gazebo.gazebo")
    rviz = select_window(windows, class_fragment="rviz2.rviz2")
    safety = select_window(
        windows,
        class_fragment="rviz2.rviz2",
        title_fragment="video_safety.rviz",
    )
    if gazebo is None or rviz is None:
        missing = [
            name
            for name, value in (("Gazebo", gazebo), ("RViz", rviz))
            if value is None
        ]
        raise RuntimeError(
            "No estan abiertas las ventanas necesarias: " + ", ".join(missing)
        )
    build_scene = await _remove_existing_managed(client)
    await client.request(
        "SetVideoSettings",
        {
            "fpsNumerator": FPS,
            "fpsDenominator": 1,
            "baseWidth": CANVAS_WIDTH,
            "baseHeight": CANVAS_HEIGHT,
            "outputWidth": CANVAS_WIDTH,
            "outputHeight": CANVAS_HEIGHT,
        },
    )
    transition_name: str | None = None
    transition_list = await client.request("GetSceneTransitionList")
    for item in transition_list.get("transitions", []):
        if not isinstance(item, dict):
            continue
        candidate = str(item.get("transitionName", ""))
        if candidate.lower() in {"fade", "fundido"}:
            transition_name = candidate
            break
    if transition_name:
        await client.request(
            "SetCurrentSceneTransition",
            {"transitionName": transition_name},
        )
        await client.request(
            "SetCurrentSceneTransitionDuration",
            {"transitionDuration": 200},
        )

    base = "http://127.0.0.1:8765"
    source_specs: dict[str, tuple[str, dict[str, Any]]] = {
        f"{MANAGED_PREFIX}Titulo": (
            "browser_source",
            _browser_settings(f"{base}/title"),
        ),
        f"{MANAGED_PREFIX}Control Center": (
            "browser_source",
            _browser_settings("http://127.0.0.1:8010/control", 1920, 1080),
        ),
        f"{MANAGED_PREFIX}Metricas": (
            "browser_source",
            _browser_settings(f"{base}/dashboard"),
        ),
        f"{MANAGED_PREFIX}Metricas Compactas": (
            "browser_source",
            _browser_settings(f"{base}/compact", 640, 960),
        ),
        f"{MANAGED_PREFIX}YOLO Anotado": (
            "browser_source",
            _browser_settings(f"{base}/view/annotated", 1440, 1080),
        ),
        f"{MANAGED_PREFIX}Camara Orbital": (
            "browser_source",
            _browser_settings(f"{base}/view/orbital", 1440, 1080),
        ),
        f"{MANAGED_PREFIX}Camara Orbital Cerca": (
            "browser_source",
            _browser_settings(
                f"{base}/view/orbital?zoom=1.55&focus_x=50&focus_y=50",
                1440,
                1080,
            ),
        ),
        f"{MANAGED_PREFIX}Camara Frontal": (
            "browser_source",
            _browser_settings(f"{base}/view/front", 1920, 1080),
        ),
        f"{MANAGED_PREFIX}YOLO Cerca": (
            "browser_source",
            _browser_settings(
                f"{base}/view/annotated?zoom=1.55&focus_x=50&focus_y=50",
                1440,
                1080,
            ),
        ),
        f"{MANAGED_PREFIX}Limites": (
            "browser_source",
            _browser_settings(f"{base}/limits"),
        ),
        f"{MANAGED_PREFIX}Emergencia": (
            "browser_source",
            _browser_settings(f"{base}/emergency"),
        ),
        f"{MANAGED_PREFIX}Gazebo": (
            "xcomposite_input",
            _window_settings(gazebo),
        ),
        f"{MANAGED_PREFIX}RViz Navegacion": (
            "xcomposite_input",
            _window_settings(rviz),
        ),
    }
    safety_source = f"{MANAGED_PREFIX}RViz Seguridad"
    if safety is not None:
        source_specs[safety_source] = (
            "xcomposite_input",
            _window_settings(safety),
        )
    else:
        safety_source = f"{MANAGED_PREFIX}RViz Navegacion"

    layouts = _scene_layouts(safety_source)
    created: set[str] = set()
    for scene in SCENES:
        await client.request("CreateScene", {"sceneName": scene})
        for placement in layouts[scene]:
            await _add_source(client, scene, placement, source_specs, created)
    await client.request("SetCurrentProgramScene", {"sceneName": "01_CONTROL_CENTER"})
    await client.request(
        "RemoveScene",
        {"sceneName": build_scene},
        allow_failure=True,
    )
    audio = await _configure_audio(client)
    return {
        "obs_version": version.get("obsVersion"),
        "websocket_version": version.get("obsWebSocketVersion"),
        "scenes": len(SCENES),
        "sources": len(created),
        "safety_rviz_dedicated": safety is not None,
        "audio": audio,
        "canvas": f"{CANVAS_WIDTH}x{CANVAS_HEIGHT}@{FPS}",
        "transition": (
            f"{transition_name} 200 ms" if transition_name else "current OBS default"
        ),
    }


async def audit_collection(client: ObsClient) -> tuple[dict[str, Any], bool]:
    scene_response = await client.request("GetSceneList")
    scenes = [
        str(item.get("sceneName"))
        for item in scene_response.get("scenes", [])
        if isinstance(item, dict)
    ]
    input_response = await client.request("GetInputList")
    inputs = [
        str(item.get("inputName"))
        for item in input_response.get("inputs", [])
        if isinstance(item, dict)
    ]
    video = await client.request("GetVideoSettings")
    transition = await client.request("GetCurrentSceneTransition")
    record = await client.request("GetRecordStatus")
    missing_scenes = [name for name in SCENES if name not in scenes]
    required_inputs = [
        f"{MANAGED_PREFIX}Control Center",
        f"{MANAGED_PREFIX}Gazebo",
        f"{MANAGED_PREFIX}RViz Navegacion",
        f"{MANAGED_PREFIX}YOLO Anotado",
        f"{MANAGED_PREFIX}Camara Orbital",
        f"{MANAGED_PREFIX}Camara Orbital Cerca",
        f"{MANAGED_PREFIX}Camara Frontal",
        f"{MANAGED_PREFIX}YOLO Cerca",
        f"{MANAGED_PREFIX}Metricas",
    ]
    missing_inputs = [name for name in required_inputs if name not in inputs]
    audio_tracks: dict[str, dict[str, bool]] = {}
    for input_name in ("Desktop Audio", "Mic/Aux"):
        if input_name in inputs:
            response = await client.request(
                "GetInputAudioTracks",
                {"inputName": input_name},
            )
            tracks = response.get("inputAudioTracks")
            if isinstance(tracks, dict):
                audio_tracks[input_name] = {
                    str(key): bool(value) for key, value in tracks.items()
                }
    desktop_tracks = audio_tracks.get("Desktop Audio", {})
    microphone_tracks = audio_tracks.get("Mic/Aux", {})
    audio_ok = (
        desktop_tracks.get("1") is True
        and desktop_tracks.get("2") is False
        and desktop_tracks.get("3") is True
        and microphone_tracks.get("1") is True
        and microphone_tracks.get("2") is True
        and microphone_tracks.get("3") is False
    )
    video_ok = (
        int(video.get("baseWidth", 0)) == CANVAS_WIDTH
        and int(video.get("baseHeight", 0)) == CANVAS_HEIGHT
        and int(video.get("outputWidth", 0)) == CANVAS_WIDTH
        and int(video.get("outputHeight", 0)) == CANVAS_HEIGHT
        and int(video.get("fpsNumerator", 0)) == FPS
        and int(video.get("fpsDenominator", 0)) == 1
    )
    profile_ini = obs_root() / "basic" / "profiles" / PROFILE_NAME / "basic.ini"
    profile = _config_parser()
    if profile_ini.is_file():
        profile.read(profile_ini, encoding="utf-8")
    profile_ok = (
        profile.get("Output", "Mode", fallback="") == "Advanced"
        and profile.get("AdvOut", "RecTracks", fallback="") == "7"
        and profile.get("AdvOut", "RecFormat2", fallback="") == "mkv"
        and profile.get("AdvOut", "RecEncoder", fallback="") == "ffmpeg_nvenc"
    )
    encoder_path = (
        obs_root() / "basic" / "profiles" / PROFILE_NAME / "recordEncoder.json"
    )
    try:
        encoder = json.loads(encoder_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        encoder = {}
    encoder_ok = (
        encoder.get("rate_control") == "CQP"
        and int(encoder.get("cqp", -1)) == 20
        and encoder.get("preset") == "p5"
        and int(encoder.get("keyint_sec", -1)) == 2
    )
    transition_ok = (
        str(transition.get("transitionName", "")).lower() in {"fade", "fundido"}
        and int(transition.get("transitionDuration", 0)) == 200
    )
    ok = (
        not missing_scenes
        and not missing_inputs
        and video_ok
        and profile_ok
        and audio_ok
        and encoder_ok
        and transition_ok
    )
    return (
        {
            "ok": ok,
            "current_scene": scene_response.get("currentProgramSceneName"),
            "scene_count": len(scenes),
            "managed_scene_count": sum(name in scenes for name in SCENES),
            "missing_scenes": missing_scenes,
            "missing_inputs": missing_inputs,
            "video": video,
            "profile_ok": profile_ok,
            "encoder_ok": encoder_ok,
            "audio_ok": audio_ok,
            "audio_tracks": audio_tracks,
            "transition_ok": transition_ok,
            "transition": transition,
            "recording": bool(record.get("outputActive")),
            "recording_path": record.get("outputPath"),
        },
        ok,
    )


async def save_scene_screenshot(
    client: ObsClient,
    scene: str,
    destination: Path,
    width: int,
) -> dict[str, Any]:
    if scene not in SCENES:
        raise RuntimeError(f"Escena desconocida: {scene}")
    response = await client.request(
        "GetSourceScreenshot",
        {
            "sourceName": scene,
            "imageFormat": "png",
            "imageWidth": width,
        },
    )
    data_url = response.get("imageData")
    if not isinstance(data_url, str) or "," not in data_url:
        raise RuntimeError("OBS no devolvio una captura valida.")
    payload = base64.b64decode(data_url.split(",", 1)[1])
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(payload)
    return {"scene": scene, "path": str(destination), "bytes": len(payload)}


async def _run_obs_command(args: argparse.Namespace) -> int:
    password = _load_websocket_password()
    async with ObsClient(args.uri, password) as client:
        if args.command == "configure":
            result = await configure_collection(client)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.command == "audit":
            result, ok = await audit_collection(client)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if ok else 1
        if args.command == "scene":
            if args.scene_name not in SCENES:
                raise RuntimeError(f"Escena no valida. Opciones: {', '.join(SCENES)}")
            await client.request(
                "SetCurrentProgramScene",
                {"sceneName": args.scene_name},
            )
            print(args.scene_name)
            return 0
        if args.command == "screenshot":
            result = await save_scene_screenshot(
                client,
                args.scene_name,
                Path(args.output).expanduser().resolve(),
                args.width,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.command == "record-smoke":
            status = await client.request("GetRecordStatus")
            if status.get("outputActive"):
                raise RuntimeError("OBS ya estaba grabando; no se inicio el smoke.")
            await client.request("StartRecord")
            await asyncio.sleep(args.seconds)
            result = await client.request("StopRecord")
            print(
                json.dumps(
                    {
                        "seconds": args.seconds,
                        "output_path": result.get("outputPath"),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        if args.command == "record-status":
            status = await client.request("GetRecordStatus")
            print(json.dumps(status, ensure_ascii=False, indent=2))
            return 3 if status.get("outputActive") else 0
    return 2


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--uri",
        default="ws://127.0.0.1:4455",
        help="Endpoint loopback de OBS WebSocket.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser(
        "bootstrap",
        help="Crea copia de seguridad, perfil 1440p y habilita WebSocket local.",
    )
    subparsers.add_parser("configure", help="Reconstruye las escenas gestionadas.")
    subparsers.add_parser("audit", help="Valida perfil, escenas, fuentes y grabacion.")
    scene = subparsers.add_parser("scene", help="Selecciona una escena de programa.")
    scene.add_argument("scene_name")
    screenshot = subparsers.add_parser(
        "screenshot",
        help="Guarda una captura PNG de una escena.",
    )
    screenshot.add_argument("scene_name")
    screenshot.add_argument("output")
    screenshot.add_argument("--width", type=int, default=1280)
    smoke = subparsers.add_parser(
        "record-smoke",
        help="Graba y detiene una muestra corta.",
    )
    smoke.add_argument("--seconds", type=float, default=5.0)
    subparsers.add_parser("record-status", help="Consulta si OBS esta grabando.")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    try:
        if args.command == "bootstrap":
            result = bootstrap_profile()
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        return asyncio.run(_run_obs_command(args))
    except Exception as exc:  # noqa: BLE001 - normalize local OBS CLI failures.
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
