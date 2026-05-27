from __future__ import annotations

from pathlib import Path
from time import perf_counter
from typing import Annotated
import os

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from intent_parser import RuleIntentParser
from safety_supervisor import SafetySupervisor
from task_manager import TaskManager

from .activity_store import ActivityStore
from .asr import build_transcriber
from .config import GatewaySettings, get_settings
from .observability import (
    MetricsStore,
    build_command_id,
    build_run_id,
    diagnostics_bundle_path,
)
from .ros_client import RosOrchestratorClient


class TextCommandRequest(BaseModel):
    text: str
    auto_confirm: bool = False
    source: str = "text"


class PreviewTextRequest(BaseModel):
    text: str
    source: str = "preview_text"


class EnvironmentUpdateRequest(BaseModel):
    name: str
    x_m: float
    y_m: float
    source: str = "manual"
    kind: str = "semantic_zone"
    confidence: float = 1.0
    validated: bool = True


ACTION_CONTRACT: tuple[dict[str, object], ...] = (
    {
        "action": "stop",
        "target": "system",
        "examples": ["robot para", "stop"],
        "safety": "always_allowed",
        "adapter": "emergency_stop_or_runtime_stop",
    },
    {
        "action": "move_forward",
        "target": "base",
        "examples": ["robot, avanza medio metro", "avanza 1 metro"],
        "safety": "bounded_distance",
        "adapter": "go2_velocity_or_mock",
    },
    {
        "action": "move_backward",
        "target": "base",
        "examples": ["robot, retrocede medio metro", "atras 1 metro"],
        "safety": "bounded_distance",
        "adapter": "go2_velocity_or_mock",
    },
    {
        "action": "turn_left",
        "target": "base",
        "examples": ["gira izquierda 45 grados"],
        "safety": "bounded_turn",
        "adapter": "go2_yaw_or_mock",
    },
    {
        "action": "turn_right",
        "target": "base",
        "examples": ["gira derecha 45 grados"],
        "safety": "bounded_turn",
        "adapter": "go2_yaw_or_mock",
    },
    {
        "action": "go_to_pose",
        "target": "base",
        "examples": ["navega a x 1 y 2", "ve a la zona de inspeccion"],
        "safety": "requires_confirmation",
        "adapter": "nav2/NavigateToPose",
    },
    {
        "action": "return_home",
        "target": "base",
        "examples": ["vuelve al origen", "return home"],
        "safety": "requires_confirmation",
        "adapter": "nav2/NavigateToPose(home)",
    },
    {
        "action": "approach_marker",
        "target": "base",
        "examples": ["acercate al marcador aruco 23"],
        "safety": "requires_confirmation",
        "adapter": "aruco_pose_to_nav2_goal",
    },
    {
        "action": "patrol_route",
        "target": "base",
        "examples": ["patrulla la ruta de inspeccion", "haz una ronda de seguridad"],
        "safety": "requires_confirmation",
        "adapter": "nav2/sequential_NavigateToPose",
    },
    {
        "action": "patrol_hazardous_zones",
        "target": "base",
        "examples": ["patrulla las zonas peligrosas", "haz ronda de riesgo"],
        "safety": "requires_confirmation",
        "adapter": "nav2/sequential_NavigateToPose(hazardous_zones)",
    },
    {
        "action": "explore_environment",
        "target": "base",
        "examples": ["explora el laboratorio", "mapea el entorno"],
        "safety": "requires_confirmation",
        "adapter": "nav2/sequential_NavigateToPose(scripted_exploration_mock)",
    },
    {
        "action": "emergency_abort_to_safe_zone",
        "target": "system",
        "examples": ["aborta emergencia a zona segura", "parada segura"],
        "safety": "always_allowed_priority_preempt",
        "adapter": "cancel_nav2_clear_queues_stop_cmd_vel_then_safe_zone",
    },
    {
        "action": "inspect_hazard_zone",
        "target": "task",
        "examples": ["inspecciona el vertido peligroso"],
        "safety": "requires_confirmation",
        "adapter": "nav2_to_hazard_zone_then_camera_mock",
    },
    {
        "action": "find_visual_target",
        "target": "task",
        "examples": ["busca el punto amarillo", "ve al objeto amarillo"],
        "safety": "requires_confirmation",
        "adapter": "camera/color_target_mock_to_nav2_goal",
    },
    {
        "action": "go_to_charging_station",
        "target": "base",
        "examples": ["ve a la estacion de carga", "recarga bateria"],
        "safety": "requires_confirmation",
        "adapter": "nav2/NavigateToPose(charging_station)",
    },
    {
        "action": "report_status",
        "target": "system",
        "examples": ["robot, estado", "diagnostico"],
        "safety": "read_only",
        "adapter": "runtime_status_snapshot",
    },
    {
        "action": "inspect_marker",
        "target": "task",
        "examples": ["inspecciona el marcador 23"],
        "safety": "requires_confirmation",
        "adapter": "aruco_pose_to_moveit_basic_inspection",
    },
    {
        "action": "pick_marker_object",
        "target": "task",
        "examples": ["recoge la muestra del marcador aruco 23"],
        "safety": "requires_confirmation",
        "adapter": "aruco_pose_to_moveit_basic_pick_mock",
    },
    {
        "action": "arm_ready",
        "target": "arm",
        "examples": ["prepara brazo"],
        "safety": "requires_confirmation",
        "adapter": "moveit_d1_basic_action_mock",
    },
    {
        "action": "arm_stow",
        "target": "arm",
        "examples": ["recoge brazo"],
        "safety": "requires_confirmation",
        "adapter": "moveit_d1_basic_action_mock",
    },
    {
        "action": "gripper_open",
        "target": "arm",
        "examples": ["abre pinza"],
        "safety": "requires_confirmation",
        "adapter": "moveit_d1_basic_action_mock",
    },
    {
        "action": "gripper_close",
        "target": "arm",
        "examples": ["cierra pinza"],
        "safety": "requires_confirmation",
        "adapter": "moveit_d1_basic_action_mock",
    },
    {
        "action": "take_snapshot",
        "target": "vision",
        "examples": ["saca una foto", "captura camara externa"],
        "safety": "read_only",
        "adapter": "camera_snapshot",
    },
)


def _dump_model(model: BaseModel) -> dict[str, object]:
    if hasattr(model, "model_dump"):
        return model.model_dump()
    return model.dict()


def _round_durations(
    *,
    transcription_seconds: float = 0.0,
    parsing_seconds: float = 0.0,
    execution_seconds: float = 0.0,
    total_seconds: float = 0.0,
) -> dict[str, float]:
    return {
        "transcription_seconds": round(max(transcription_seconds, 0.0), 6),
        "parsing_seconds": round(max(parsing_seconds, 0.0), 6),
        "execution_seconds": round(max(execution_seconds, 0.0), 6),
        "total_seconds": round(max(total_seconds, 0.0), 6),
    }


def _outcome_summary(outcome: dict[str, object] | None) -> dict[str, object] | None:
    if outcome is None:
        return None

    safety = outcome.get("safety")
    safety_level = safety.get("safety_level") if isinstance(safety, dict) else None
    return {
        "accepted": outcome.get("accepted"),
        "executed": outcome.get("executed"),
        "requires_confirmation": outcome.get("requires_confirmation"),
        "state_after": outcome.get("state_after"),
        "safety_level": safety_level,
    }


def _label_value(value: object | None) -> str | None:
    if value is None:
        return None
    if hasattr(value, "value"):
        return str(value.value)
    return str(value)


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
    safety_supervisor = SafetySupervisor()
    task_manager = TaskManager(log_path=resolved_settings.command_log_path)
    transcriber = build_transcriber(resolved_settings)
    activity_store = ActivityStore(resolved_settings.activity_root)
    run_id = build_run_id()
    metrics_store = MetricsStore(resolved_settings.diagnostics_root)
    environment_state: dict[str, dict[str, object]] = {
        "safe_zone": {
            "name": "safe_zone",
            "label": "Zona Segura / Inicio",
            "x_m": -2.0,
            "y_m": -0.5,
            "kind": "known_map_zone",
            "source": "sim_catalog",
            "confidence": 1.0,
            "validated": True,
        },
        "inspection_station": {
            "name": "inspection_station",
            "label": "Estacion 23 - Inspeccion critica",
            "x_m": 1.0,
            "y_m": 2.0,
            "kind": "known_map_zone",
            "source": "sim_catalog",
            "confidence": 1.0,
            "validated": True,
        },
        "charging_station": {
            "name": "charging_station",
            "label": "Zona de Carga Bateria",
            "x_m": -1.5,
            "y_m": -1.2,
            "kind": "known_map_zone",
            "source": "sim_catalog",
            "confidence": 1.0,
            "validated": True,
        },
    }
    ros_client = (
        RosOrchestratorClient(
            resolved_settings.ros_service_name, language=resolved_settings.language
        )
        if resolved_settings.use_ros_orchestrator
        else None
    )
    mode_name = "ros_service_proxy" if ros_client is not None else "mock_runtime"

    app.state.settings = resolved_settings
    app.state.parser = parser
    app.state.safety_supervisor = safety_supervisor
    app.state.task_manager = task_manager
    app.state.transcriber = transcriber
    app.state.ros_client = ros_client
    app.state.activity_store = activity_store
    app.state.metrics_store = metrics_store
    app.state.run_id = run_id
    app.state.mode_name = mode_name
    app.state.environment_state = environment_state

    static_dir = Path(resolved_settings.static_dir)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.get("/demo")
    async def demo() -> FileResponse:
        return FileResponse(static_dir / "demo.html")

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
            "run_id": run_id,
            "mode": mode_name,
            "target_mode": os.getenv("TFG_TARGET_MODE", "SIMULATION").strip().upper(),
            "real_motion_enabled": os.getenv("TFG_GO2_REAL_MOTION_ENABLE", "0").lower()
            in {"1", "true", "yes"},
        }

    @app.get("/api/action-contract")
    async def action_contract() -> dict[str, object]:
        return {
            "version": "2026.05.sim-real-contract-v6",
            "default_mode": mode_name,
            "actions": ACTION_CONTRACT,
            "deployment_modes": {
                "SIMULATION": {
                    "base_motion": "enabled: Gazebo/TurtleBot3 via /cmd_vel and Nav2",
                    "navigation": "enabled on tfg_semantic_demo map",
                    "vision": "mock sensor_msgs/Image replaceable by Go2/RealSense topics",
                    "arm": "mock JointState/markers replaceable by MoveIt/D1",
                },
                "HARDWARE_SAFE_LAB": {
                    "base_motion": "blocked by default until Unitree runtime is validated",
                    "navigation": "blocked without a real lab map and stable map->odom->base_link TF",
                    "vision": "read-only through camera bridges and ROS image topics",
                    "arm": "blocked until D1/MoveIt contract is delivered",
                    "allowed_without_motion": [
                        "report_status",
                        "take_snapshot",
                        "stop",
                        "emergency_abort_to_safe_zone_as_stop_only",
                    ],
                },
            },
            "dynamic_environment": {
                "status": "enabled",
                "read_endpoint": "/api/environment",
                "update_endpoint": "/api/update-environment",
                "note": "Los destinos descubiertos son visibles para HRI; el bloqueo estricto de destinos no validados se hara al activar percepcion real.",
            },
            "safety": {
                "unknown": "blocked",
                "arm": "requires_confirmation",
                "navigation": "requires_confirmation",
                "geofence": "software_polygon_blocks_outside_goals",
                "velocity_clamp": "manual_cmd_vel_limited_before_publish",
                "hard_stop": "priority_endpoint_posts_stop_without_safe_zone_motion",
                "hard_stop_endpoint": "/api/emergency-stop",
                "emergency_abort": "priority_preempt_to_safe_zone",
                "vision_read_only": "allowed",
                "mock_perception_arm": "requires_confirmation_and_is_not_hardware",
            },
        }

    @app.get("/api/environment")
    async def environment() -> dict[str, object]:
        zones = sorted(environment_state.values(), key=lambda item: str(item["name"]))
        return {
            "mode": mode_name,
            "known_zones": zones,
            "validated_count": sum(1 for zone in zones if bool(zone.get("validated"))),
        }

    @app.post("/api/update-environment")
    async def update_environment(update: EnvironmentUpdateRequest) -> dict[str, object]:
        if not update.name.strip():
            raise HTTPException(status_code=400, detail="El nombre de zona no puede estar vacio.")
        if not 0.0 <= update.confidence <= 1.0:
            raise HTTPException(status_code=400, detail="confidence debe estar entre 0 y 1.")
        key = update.name.strip().lower().replace(" ", "_")
        record = {
            "name": key,
            "label": update.name.strip(),
            "x_m": round(update.x_m, 3),
            "y_m": round(update.y_m, 3),
            "kind": update.kind,
            "source": update.source,
            "confidence": round(update.confidence, 3),
            "validated": update.validated,
        }
        environment_state[key] = record
        return {"accepted": True, "zone": record, "known_zones": len(environment_state)}

    @app.get("/api/status")
    async def status() -> dict[str, object]:
        if ros_client is not None:
            return {
                "mode": mode_name,
                "run_id": run_id,
                "service_name": resolved_settings.ros_service_name,
                "activity_root": str(resolved_settings.activity_root),
                "command_log_path": str(resolved_settings.command_log_path),
                "diagnostics_root": str(resolved_settings.diagnostics_root),
            }
        snapshot = task_manager.snapshot()
        snapshot["activity_root"] = str(resolved_settings.activity_root)
        snapshot["command_log_path"] = str(resolved_settings.command_log_path)
        snapshot["diagnostics_root"] = str(resolved_settings.diagnostics_root)
        snapshot["run_id"] = run_id
        snapshot["mode"] = mode_name
        return snapshot

    @app.get("/api/metrics")
    async def metrics() -> dict[str, object]:
        payload = metrics_store.snapshot()
        payload["run_id"] = run_id
        payload["mode"] = mode_name
        return payload

    @app.get("/api/diagnostics/summary")
    async def diagnostics_summary() -> dict[str, object]:
        recent_items = activity_store.recent(5)
        latest_bundle = diagnostics_bundle_path(resolved_settings.diagnostics_root)
        return {
            "status": "ok",
            "run_id": run_id,
            "mode": mode_name,
            "health": {
                "transcriber": resolved_settings.transcriber_backend,
                "language": resolved_settings.language,
                "ros_orchestrator": resolved_settings.use_ros_orchestrator,
            },
            "paths": {
                "activity_root": str(resolved_settings.activity_root),
                "command_log_path": str(resolved_settings.command_log_path),
                "diagnostics_root": str(resolved_settings.diagnostics_root),
                "bundle_latest": str(latest_bundle),
            },
            "artifacts": {
                "bundle_latest_exists": latest_bundle.exists(),
                "recent_activity_count": len(recent_items),
                "latest_event_id": (
                    recent_items[0]["event_id"] if recent_items else None
                ),
                "metrics": metrics_store.snapshot()["totals"],
            },
        }

    @app.get("/api/diagnostics/bundle/latest")
    async def diagnostics_bundle_latest() -> FileResponse:
        latest_bundle = diagnostics_bundle_path(resolved_settings.diagnostics_root)
        if not latest_bundle.exists():
            raise HTTPException(
                status_code=404,
                detail="Todavia no existe un bundle diagnostico generado.",
            )
        return FileResponse(latest_bundle)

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
        command_id = build_command_id()
        total_started_at = perf_counter()
        if ros_client is not None:
            try:
                execution_started_at = perf_counter()
                payload = ros_client.submit_text_command(
                    text=request.text,
                    source=request.source,
                    auto_confirm=request.auto_confirm,
                )
                execution_seconds = perf_counter() - execution_started_at
            except RuntimeError as exc:
                durations = _round_durations(
                    execution_seconds=0.0,
                    total_seconds=perf_counter() - total_started_at,
                )
                activity_store.record_event(
                    run_id=run_id,
                    command_id=command_id,
                    mode=mode_name,
                    input_type="text",
                    source=request.source,
                    auto_confirm=request.auto_confirm,
                    request_size_bytes=len(request.text.encode("utf-8")),
                    durations=durations,
                    error_code="ros_service_error",
                    error=str(exc),
                )
                metrics_store.record_command(
                    source=request.source,
                    mode=mode_name,
                    action=None,
                    requires_confirmation=False,
                    error_code="ros_service_error",
                    durations=durations,
                )
                raise HTTPException(status_code=503, detail=str(exc)) from exc

            durations = _round_durations(
                execution_seconds=execution_seconds,
                total_seconds=perf_counter() - total_started_at,
            )
            activity_store.record_event(
                run_id=run_id,
                command_id=command_id,
                mode=mode_name,
                input_type="text",
                source=request.source,
                auto_confirm=request.auto_confirm,
                request_size_bytes=len(request.text.encode("utf-8")),
                transcription=payload.get("transcription"),
                command=payload.get("command"),
                outcome=payload.get("outcome"),
                outcome_summary=_outcome_summary(payload.get("outcome")),
                durations=durations,
            )
            metrics_store.record_command(
                source=request.source,
                mode=mode_name,
                action=_label_value(payload["command"].get("action")),
                requires_confirmation=bool(
                    payload["outcome"].get("requires_confirmation")
                ),
                error_code=None,
                durations=durations,
            )
            return payload

        parsing_started_at = perf_counter()
        command = parser.parse(request.text, source=request.source)
        parsing_seconds = perf_counter() - parsing_started_at
        execution_started_at = perf_counter()
        outcome = task_manager.handle_command(
            command, auto_confirm=request.auto_confirm
        )
        execution_seconds = perf_counter() - execution_started_at
        payload = {
            "transcription": {
                "backend": "text",
                "transcript": request.text,
                "language": resolved_settings.language,
            },
            "command": _dump_model(command),
            "outcome": _dump_model(outcome),
        }
        durations = _round_durations(
            parsing_seconds=parsing_seconds,
            execution_seconds=execution_seconds,
            total_seconds=perf_counter() - total_started_at,
        )
        activity_store.record_event(
            run_id=run_id,
            command_id=command_id,
            mode=mode_name,
            input_type="text",
            source=request.source,
            auto_confirm=request.auto_confirm,
            request_size_bytes=len(request.text.encode("utf-8")),
            transcription=payload["transcription"],
            command=payload["command"],
            outcome=payload["outcome"],
            outcome_summary=_outcome_summary(payload["outcome"]),
            durations=durations,
        )
        metrics_store.record_command(
            source=request.source,
            mode=mode_name,
            action=_label_value(payload["command"].get("action")),
            requires_confirmation=bool(payload["outcome"].get("requires_confirmation")),
            error_code=None,
            durations=durations,
        )
        return payload

    @app.post("/api/emergency-stop")
    async def emergency_stop() -> dict[str, object]:
        """Priority stop path for the demo UI.

        This intentionally uses the plain `stop` action, not the safe-zone abort,
        so it does not start a new navigation after cutting motion.
        """
        command_id = build_command_id()
        total_started_at = perf_counter()
        stop_text = "robot para"
        source = "demo_hard_stop"
        if ros_client is not None:
            direct_zero_twist_published = False
            direct_zero_twist_error: str | None = None
            try:
                direct_zero_twist_published = ros_client.publish_zero_twist()
            except RuntimeError as exc:
                direct_zero_twist_error = str(exc)
            try:
                execution_started_at = perf_counter()
                payload = ros_client.submit_text_command(
                    text=stop_text,
                    source=source,
                    auto_confirm=True,
                )
                execution_seconds = perf_counter() - execution_started_at
            except RuntimeError as exc:
                durations = _round_durations(
                    total_seconds=perf_counter() - total_started_at,
                )
                activity_store.record_event(
                    run_id=run_id,
                    command_id=command_id,
                    mode=mode_name,
                    input_type="text",
                    source=source,
                    auto_confirm=True,
                    request_size_bytes=len(stop_text.encode("utf-8")),
                    durations=durations,
                    error_code="ros_service_error",
                    error=str(exc),
                )
                metrics_store.record_command(
                    source=source,
                    mode=mode_name,
                    action="stop",
                    requires_confirmation=False,
                    error_code="ros_service_error",
                    durations=durations,
                )
                raise HTTPException(status_code=503, detail=str(exc)) from exc

            durations = _round_durations(
                execution_seconds=execution_seconds,
                total_seconds=perf_counter() - total_started_at,
            )
            activity_store.record_event(
                run_id=run_id,
                command_id=command_id,
                mode=mode_name,
                input_type="text",
                source=source,
                auto_confirm=True,
                request_size_bytes=len(stop_text.encode("utf-8")),
                transcription=payload.get("transcription"),
                command=payload.get("command"),
                outcome=payload.get("outcome"),
                outcome_summary=_outcome_summary(payload.get("outcome")),
                durations=durations,
            )
            metrics_store.record_command(
                source=source,
                mode=mode_name,
                action=_label_value(payload["command"].get("action")),
                requires_confirmation=bool(
                    payload["outcome"].get("requires_confirmation")
                ),
                error_code=None,
                durations=durations,
            )
            payload["emergency_stop"] = {
                "kind": "hard_stop",
                "safe_zone_navigation_started": False,
                "direct_zero_twist_published": direct_zero_twist_published,
                "direct_zero_twist_error": direct_zero_twist_error,
            }
            return payload

        parsing_started_at = perf_counter()
        command = parser.parse(stop_text, source=source)
        parsing_seconds = perf_counter() - parsing_started_at
        execution_started_at = perf_counter()
        outcome = task_manager.handle_command(command, auto_confirm=True)
        execution_seconds = perf_counter() - execution_started_at
        payload = {
            "transcription": {
                "backend": "text",
                "transcript": stop_text,
                "language": resolved_settings.language,
            },
            "command": _dump_model(command),
            "outcome": _dump_model(outcome),
            "emergency_stop": {
                "kind": "hard_stop",
                "safe_zone_navigation_started": False,
                "direct_zero_twist_published": False,
                "direct_zero_twist_error": "mock_runtime_without_ros_publisher",
            },
        }
        durations = _round_durations(
            parsing_seconds=parsing_seconds,
            execution_seconds=execution_seconds,
            total_seconds=perf_counter() - total_started_at,
        )
        activity_store.record_event(
            run_id=run_id,
            command_id=command_id,
            mode=mode_name,
            input_type="text",
            source=source,
            auto_confirm=True,
            request_size_bytes=len(stop_text.encode("utf-8")),
            transcription=payload["transcription"],
            command=payload["command"],
            outcome=payload["outcome"],
            outcome_summary=_outcome_summary(payload["outcome"]),
            durations=durations,
        )
        metrics_store.record_command(
            source=source,
            mode=mode_name,
            action=_label_value(payload["command"].get("action")),
            requires_confirmation=bool(payload["outcome"].get("requires_confirmation")),
            error_code=None,
            durations=durations,
        )
        return payload

    @app.post("/api/preview-command")
    async def preview_command(request: PreviewTextRequest) -> dict[str, object]:
        total_started_at = perf_counter()
        parsing_started_at = perf_counter()
        command = parser.parse(request.text, source=request.source)
        parsing_seconds = perf_counter() - parsing_started_at
        safety = safety_supervisor.evaluate(command)
        return {
            "transcription": {
                "backend": "text",
                "transcript": request.text,
                "language": resolved_settings.language,
            },
            "command": _dump_model(command),
            "safety": _dump_model(safety),
            "preview": {
                "would_execute": bool(safety.allowed and not safety.requires_confirmation),
                "requires_confirmation": bool(safety.requires_confirmation),
                "mode": mode_name,
            },
            "durations": _round_durations(
                parsing_seconds=parsing_seconds,
                total_seconds=perf_counter() - total_started_at,
            ),
        }

    @app.post("/api/audio-command")
    async def audio_command(
        audio: Annotated[UploadFile, File()],
        auto_confirm: Annotated[bool, Form()] = False,
        mock_transcript: Annotated[str | None, Form()] = None,
    ) -> dict[str, object]:
        command_id = build_command_id()
        total_started_at = perf_counter()
        audio_bytes = await audio.read()
        if not audio_bytes:
            raise HTTPException(
                status_code=400, detail="El archivo de audio esta vacio."
            )

        request_filename = audio.filename or "audio.webm"
        request_mime_type = audio.content_type or "application/octet-stream"

        try:
            transcription_started_at = perf_counter()
            transcription = transcriber.transcribe(
                audio_bytes,
                filename=request_filename,
                mime_type=request_mime_type,
                mock_transcript=mock_transcript,
            )
            transcription_seconds = perf_counter() - transcription_started_at
        except RuntimeError as exc:
            durations = _round_durations(
                total_seconds=perf_counter() - total_started_at,
            )
            activity_store.record_event(
                run_id=run_id,
                command_id=command_id,
                mode=mode_name,
                input_type="audio",
                source="audio",
                auto_confirm=auto_confirm,
                request_filename=request_filename,
                request_mime_type=request_mime_type,
                request_size_bytes=len(audio_bytes),
                audio_bytes=audio_bytes,
                durations=durations,
                error_code="transcriber_unavailable",
                error=str(exc),
            )
            metrics_store.record_command(
                source="audio",
                mode=mode_name,
                action=None,
                requires_confirmation=False,
                error_code="transcriber_unavailable",
                durations=durations,
            )
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        if ros_client is not None:
            try:
                execution_started_at = perf_counter()
                payload = ros_client.submit_text_command(
                    text=transcription.transcript,
                    source="audio",
                    auto_confirm=auto_confirm,
                )
                execution_seconds = perf_counter() - execution_started_at
            except RuntimeError as exc:
                durations = _round_durations(
                    transcription_seconds=transcription_seconds,
                    total_seconds=perf_counter() - total_started_at,
                )
                activity_store.record_event(
                    run_id=run_id,
                    command_id=command_id,
                    mode=mode_name,
                    input_type="audio",
                    source="audio",
                    auto_confirm=auto_confirm,
                    request_filename=request_filename,
                    request_mime_type=request_mime_type,
                    request_size_bytes=len(audio_bytes),
                    audio_bytes=audio_bytes,
                    transcription=_dump_model(transcription),
                    durations=durations,
                    error_code="ros_service_error",
                    error=str(exc),
                )
                metrics_store.record_command(
                    source="audio",
                    mode=mode_name,
                    action=None,
                    requires_confirmation=False,
                    error_code="ros_service_error",
                    durations=durations,
                )
                raise HTTPException(status_code=503, detail=str(exc)) from exc

            payload["transcription"] = _dump_model(transcription)
            durations = _round_durations(
                transcription_seconds=transcription_seconds,
                execution_seconds=execution_seconds,
                total_seconds=perf_counter() - total_started_at,
            )
            activity_store.record_event(
                run_id=run_id,
                command_id=command_id,
                mode=mode_name,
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
                outcome_summary=_outcome_summary(payload.get("outcome")),
                durations=durations,
            )
            metrics_store.record_command(
                source="audio",
                mode=mode_name,
                action=_label_value(payload["command"].get("action")),
                requires_confirmation=bool(
                    payload["outcome"].get("requires_confirmation")
                ),
                error_code=None,
                durations=durations,
            )
            return payload

        parsing_started_at = perf_counter()
        command = parser.parse(transcription.transcript, source="audio")
        parsing_seconds = perf_counter() - parsing_started_at
        execution_started_at = perf_counter()
        outcome = task_manager.handle_command(command, auto_confirm=auto_confirm)
        execution_seconds = perf_counter() - execution_started_at
        payload = {
            "transcription": _dump_model(transcription),
            "command": _dump_model(command),
            "outcome": _dump_model(outcome),
        }
        durations = _round_durations(
            transcription_seconds=transcription_seconds,
            parsing_seconds=parsing_seconds,
            execution_seconds=execution_seconds,
            total_seconds=perf_counter() - total_started_at,
        )
        activity_store.record_event(
            run_id=run_id,
            command_id=command_id,
            mode=mode_name,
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
            outcome_summary=_outcome_summary(payload["outcome"]),
            durations=durations,
        )
        metrics_store.record_command(
            source="audio",
            mode=mode_name,
            action=_label_value(payload["command"].get("action")),
            requires_confirmation=bool(payload["outcome"].get("requires_confirmation")),
            error_code=None,
            durations=durations,
        )
        return payload

    @app.post("/api/audio-preview")
    async def audio_preview(
        audio: Annotated[UploadFile, File()],
        mock_transcript: Annotated[str | None, Form()] = None,
    ) -> dict[str, object]:
        total_started_at = perf_counter()
        audio_bytes = await audio.read()
        if not audio_bytes:
            raise HTTPException(
                status_code=400, detail="El archivo de audio esta vacio."
            )

        request_filename = audio.filename or "audio.webm"
        request_mime_type = audio.content_type or "application/octet-stream"

        try:
            transcription_started_at = perf_counter()
            transcription = transcriber.transcribe(
                audio_bytes,
                filename=request_filename,
                mime_type=request_mime_type,
                mock_transcript=mock_transcript,
            )
            transcription_seconds = perf_counter() - transcription_started_at
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        parsing_started_at = perf_counter()
        command = parser.parse(transcription.transcript, source="audio_preview")
        parsing_seconds = perf_counter() - parsing_started_at
        safety = safety_supervisor.evaluate(command)
        return {
            "transcription": _dump_model(transcription),
            "command": _dump_model(command),
            "safety": _dump_model(safety),
            "preview": {
                "would_execute": bool(safety.allowed and not safety.requires_confirmation),
                "requires_confirmation": bool(safety.requires_confirmation),
                "mode": mode_name,
            },
            "durations": _round_durations(
                transcription_seconds=transcription_seconds,
                parsing_seconds=parsing_seconds,
                total_seconds=perf_counter() - total_started_at,
            ),
        }

    return app


app = create_app()
