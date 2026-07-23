from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Annotated, Any, Optional
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .supervisor import ControlCenterSupervisor, DEFAULT_PRODUCT_SCENARIO

EvidenceFilePath = Annotated[str, Query(..., min_length=1)]

RESOURCE_GPU_SOURCES = frozenset({"nvml", "nvidia-smi"})
RESOURCE_GPU_WARNINGS = frozenset({"gpu_vram_high", "gpu_temperature_high"})
RESOURCE_GPU_ERRORS = frozenset(
    {
        "nvml_unavailable",
        "nvidia_smi_failed",
        "nvidia_smi_not_found",
        "nvidia_smi_timeout",
        "nvidia_smi_unavailable",
    }
)
SIMULATION_SNAPSHOT_MAX_BYTES = 16 * 1024 * 1024
SIMULATION_SNAPSHOT_CAMERAS = frozenset({"front", "external"})
AUDIO_PREVIEW_MAX_BYTES = 16 * 1024 * 1024
AUDIO_PREVIEW_RESPONSE_MAX_BYTES = 2 * 1024 * 1024
AUDIO_PREVIEW_GATEWAY_URL = "http://127.0.0.1:8000/api/audio-preview"
AUDIO_PREVIEW_TIMEOUT_SECONDS = 35.0


async def _post_audio_to_gateway(body: bytes, content_type: str) -> httpx.Response:
    """Forward one bounded browser recording to the loopback voice gateway."""

    timeout = httpx.Timeout(AUDIO_PREVIEW_TIMEOUT_SECONDS, connect=1.0)
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        return await client.post(
            AUDIO_PREVIEW_GATEWAY_URL,
            content=body,
            headers={
                "Accept": "application/json",
                "Content-Type": content_type,
            },
        )


def _latest_simulation_snapshot(
    repo_root: Path,
    *,
    camera: str | None = None,
) -> Path | None:
    """Return the newest bounded PPM from the simulator-owned snapshot folder."""

    snapshot_root = (repo_root / "var" / "sim_snapshots").resolve()
    candidates: list[tuple[int, str, Path]] = []
    try:
        paths = snapshot_root.glob("*.ppm")
        for candidate in paths:
            if candidate.is_symlink():
                continue
            resolved = candidate.resolve(strict=True)
            stat = resolved.stat()
            if (
                resolved.parent != snapshot_root
                or not resolved.is_file()
                or (camera is not None and f"_{camera}_" not in resolved.name)
                or stat.st_size <= 0
                or stat.st_size > SIMULATION_SNAPSHOT_MAX_BYTES
            ):
                continue
            candidates.append((stat.st_mtime_ns, resolved.name, resolved))
    except OSError:
        return None
    if not candidates:
        return None
    return max(candidates)[2]


def _resource_number(value: object) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _sanitize_resource_snapshot(snapshot: object) -> dict[str, Any]:
    """Expose bounded resource telemetry, never probe output or host secrets."""

    raw = snapshot if isinstance(snapshot, dict) else {}
    raw_ram = raw.get("ram") if isinstance(raw.get("ram"), dict) else {}
    raw_gpu = raw.get("gpu") if isinstance(raw.get("gpu"), dict) else {}

    ram: dict[str, Any] = {"available": raw_ram.get("available") is True}
    for field in ("total_mib", "available_mib", "used_mib", "used_percent"):
        value = _resource_number(raw_ram.get(field))
        if value is not None:
            ram[field] = value
    if not ram["available"]:
        ram["error"] = "meminfo_unavailable"

    devices: list[dict[str, Any]] = []
    raw_devices = raw_gpu.get("devices")
    if isinstance(raw_devices, list):
        for raw_device in raw_devices:
            if not isinstance(raw_device, dict):
                continue
            device: dict[str, Any] = {}
            for field in (
                "index",
                "memory_total_mib",
                "memory_used_mib",
                "memory_free_mib",
                "memory_used_percent",
                "temperature_c",
                "utilization_percent",
            ):
                value = _resource_number(raw_device.get(field))
                if value is not None:
                    device[field] = value
            name = raw_device.get("name")
            if (
                isinstance(name, str)
                and name.startswith(("NVIDIA ", "AMD ", "Intel "))
                and not any(
                    marker in name.lower()
                    for marker in (
                        "api_key",
                        "api-key",
                        "token",
                        "secret",
                        "password",
                        "=",
                    )
                )
            ):
                device["name"] = name
            devices.append(device)

    processes: list[dict[str, Any]] = []
    raw_processes = raw_gpu.get("processes")
    if isinstance(raw_processes, list):
        for raw_process in raw_processes:
            if not isinstance(raw_process, dict):
                continue
            process: dict[str, Any] = {}
            for field in ("pid", "memory_used_mib"):
                value = _resource_number(raw_process.get(field))
                if value is not None:
                    process[field] = value
            if process:
                processes.append(process)

    gpu: dict[str, Any] = {
        "available": raw_gpu.get("available") is True,
        "source": (
            raw_gpu.get("source")
            if isinstance(raw_gpu.get("source"), str)
            and raw_gpu.get("source") in RESOURCE_GPU_SOURCES
            else "unavailable"
        ),
        "devices": devices,
        "processes": processes,
        "warnings": (
            sorted(
                warning
                for warning in raw_gpu.get("warnings", [])
                if isinstance(warning, str) and warning in RESOURCE_GPU_WARNINGS
            )
            if isinstance(raw_gpu.get("warnings"), list)
            else []
        ),
    }
    if not gpu["available"]:
        error = raw_gpu.get("error")
        gpu["error"] = (
            error
            if isinstance(error, str) and error in RESOURCE_GPU_ERRORS
            else "resource_probe_unavailable"
        )

    return {
        "schema": "tfg.control_center.resources.v1",
        "ram": ram,
        "gpu": gpu,
        "policy": {
            "gpu_reset_allowed": False,
            "shutdown_action": "terminate_owned_processes_only",
            "cloud_required": False,
        },
    }


class SimulationStartRequest(BaseModel):
    scenario: str = DEFAULT_PRODUCT_SCENARIO
    backend: str = "whisper"
    visualizers: bool = True
    rebuild_gateway: bool = False
    force_stop_existing: bool = True


class RealSafeStartRequest(BaseModel):
    backend: str = "whisper"
    interface: str = ""
    visualizers: bool = True
    run_preflight: bool = True
    force_stop_existing: bool = True
    confirm_readonly: bool = False


class OpenToolRequest(BaseModel):
    tool: str


class CloseToolRequest(BaseModel):
    tool: Optional[str] = None


class RunTestRequest(BaseModel):
    test: str = Field(..., min_length=1)


class RealModeRequest(BaseModel):
    mode: str
    confirm_physical_presence: bool = False
    map_validated: bool = False
    allow_full: bool = False


class EvidenceExportRequest(BaseModel):
    tests: list[str] = Field(default_factory=list)
    include_diagnostics: bool = True


class RuntimeConfigRequest(BaseModel):
    ros_domain_id: Optional[str] = None
    rmw_implementation: Optional[str] = None
    ros_localhost_only: Optional[str] = None
    target_mode: Optional[str] = None
    default_scenario: Optional[str] = None
    default_backend: Optional[str] = None
    go2_interface: Optional[str] = None


class RosbagStartRequest(BaseModel):
    preset: str = "simulation_core"
    label: str = "control-center"


def create_app(supervisor: ControlCenterSupervisor | None = None) -> FastAPI:
    resolved_supervisor = supervisor or ControlCenterSupervisor()
    app = FastAPI(title="TFG Control Center", version="0.1.0")

    @app.middleware("http")
    async def reject_cross_origin_control(request: Request, call_next: Any) -> Any:
        """Keep browser-originated actuator/orchestrator calls on loopback."""

        if request.method not in {
            "GET",
            "HEAD",
            "OPTIONS",
        } and request.url.path.startswith("/api/control/"):
            origin = request.headers.get("origin")
            if origin:
                try:
                    parsed = urlsplit(origin)
                    trusted = parsed.scheme in {
                        "http",
                        "https",
                    } and parsed.hostname in {
                        "127.0.0.1",
                        "::1",
                        "localhost",
                        "testserver",
                    }
                except ValueError:
                    trusted = False
                if not trusted:
                    return JSONResponse(
                        status_code=403,
                        content={
                            "detail": "Origen web no autorizado para controlar el runtime local."
                        },
                    )
        return await call_next(request)

    static_dir = Path(__file__).resolve().parent / "static"
    app.state.supervisor = resolved_supervisor
    app.state.static_dir = static_dir
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/")
    async def root() -> FileResponse:
        return FileResponse(static_dir / "control.html")

    @app.get("/control")
    async def control() -> FileResponse:
        return FileResponse(static_dir / "control.html")

    @app.get("/demo")
    async def demo_alias() -> FileResponse:
        return FileResponse(static_dir / "control.html")

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(static_dir / "favicon.svg")

    @app.get("/api/control/health")
    async def health() -> dict[str, str]:
        return {
            "status": "ok",
            "service": "control-center",
            "control_path": "/control",
        }

    @app.get("/api/control/state")
    async def state() -> dict[str, Any]:
        payload = resolved_supervisor.state()
        return {
            **payload,
            "resources": _sanitize_resource_snapshot(payload.get("resources")),
        }

    @app.post("/api/control/audio-preview")
    async def audio_preview(http_request: Request) -> Response:
        """Keep browser audio same-origin while the gateway remains isolated."""

        content_type = http_request.headers.get("content-type", "")
        if not content_type.lower().startswith("multipart/form-data;"):
            raise HTTPException(
                status_code=415,
                detail="El audio debe enviarse como formulario multipart.",
            )

        content_length = http_request.headers.get("content-length")
        if content_length:
            try:
                declared_size = int(content_length)
            except ValueError as exc:
                raise HTTPException(
                    status_code=400,
                    detail="Tamano de audio no valido.",
                ) from exc
            if declared_size < 0 or declared_size > AUDIO_PREVIEW_MAX_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="La grabacion supera el limite de 16 MiB.",
                )

        body = bytearray()
        async for chunk in http_request.stream():
            if len(body) + len(chunk) > AUDIO_PREVIEW_MAX_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="La grabacion supera el limite de 16 MiB.",
                )
            body.extend(chunk)
        if not body:
            raise HTTPException(status_code=400, detail="La grabacion esta vacia.")

        try:
            gateway_response = await _post_audio_to_gateway(bytes(body), content_type)
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            raise HTTPException(
                status_code=503,
                detail=(
                    "El servicio de voz aun no esta listo. Pulsa Levantar todo y "
                    "espera a que el indicador Gateway muestre activo."
                ),
            ) from exc
        except httpx.RequestError as exc:
            raise HTTPException(
                status_code=502,
                detail="No se pudo comunicar con el servicio local de voz.",
            ) from exc

        response_body = gateway_response.content
        if len(response_body) > AUDIO_PREVIEW_RESPONSE_MAX_BYTES:
            raise HTTPException(
                status_code=502,
                detail="El servicio de voz devolvio una respuesta demasiado grande.",
            )
        response_content_type = gateway_response.headers.get("content-type", "")
        if not response_content_type.lower().startswith("application/json"):
            raise HTTPException(
                status_code=502,
                detail="El servicio de voz devolvio un formato inesperado.",
            )
        return Response(
            content=response_body,
            status_code=gateway_response.status_code,
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/control/simulation-snapshot")
    async def simulation_snapshot(camera: str | None = None) -> Response:
        if camera is not None and camera not in SIMULATION_SNAPSHOT_CAMERAS:
            raise HTTPException(
                status_code=404,
                detail="No hay fotografia simulada disponible.",
            )
        snapshot = _latest_simulation_snapshot(
            Path(resolved_supervisor.repo_root),
            camera=camera,
        )
        if snapshot is None:
            raise HTTPException(
                status_code=404,
                detail="No hay fotografia simulada disponible.",
            )
        try:
            payload = snapshot.read_bytes()
        except OSError as exc:
            raise HTTPException(
                status_code=404,
                detail="No hay fotografia simulada disponible.",
            ) from exc
        if (
            not payload.startswith(b"P6")
            or len(payload) > SIMULATION_SNAPSHOT_MAX_BYTES
        ):
            raise HTTPException(
                status_code=404,
                detail="No hay fotografia simulada disponible.",
            )
        return Response(
            content=payload,
            media_type="image/x-portable-pixmap",
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": (
                    f'inline; filename="ultima-fotografia-{camera or "simulada"}.ppm"'
                ),
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/control/action-context")
    async def action_context() -> dict[str, Any]:
        return resolved_supervisor.action_context()

    @app.get("/api/control/operational-guide")
    async def operational_guide() -> dict[str, Any]:
        return resolved_supervisor.operational_guide()

    @app.post("/api/control/runtime-config")
    async def runtime_config(payload: RuntimeConfigRequest) -> dict[str, Any]:
        if hasattr(payload, "model_dump"):
            updates = payload.model_dump(exclude_none=True)
        else:
            updates = payload.dict(exclude_none=True)
        try:
            return resolved_supervisor.update_runtime_config(updates)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/control/events")
    async def events(last_id: int = 0) -> StreamingResponse:
        async def stream() -> Any:
            cursor = last_id
            while True:
                new_events = resolved_supervisor.events_after(cursor)
                for event in new_events:
                    cursor = max(cursor, int(event["id"]))
                    yield f"id: {event['id']}\ndata: {json.dumps(event)}\n\n"
                await asyncio.sleep(1.0)

        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.post("/api/control/start-simulation")
    async def start_simulation(payload: SimulationStartRequest) -> dict[str, Any]:
        try:
            return resolved_supervisor.start_simulation(
                scenario=payload.scenario,
                backend=payload.backend,
                visualizers=payload.visualizers,
                rebuild_gateway=payload.rebuild_gateway,
                force_stop_existing=payload.force_stop_existing,
            )
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/control/start-real-safe")
    async def start_real_safe(payload: RealSafeStartRequest) -> dict[str, Any]:
        try:
            return resolved_supervisor.start_real_safe(
                backend=payload.backend,
                interface=payload.interface,
                visualizers=payload.visualizers,
                run_preflight=payload.run_preflight,
                force_stop_existing=payload.force_stop_existing,
                confirm_readonly=payload.confirm_readonly,
            )
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/control/stop")
    async def stop() -> dict[str, Any]:
        return resolved_supervisor.stop_runtime()

    @app.post("/api/control/emergency-stop")
    def emergency_stop() -> dict[str, Any]:
        # A sync endpoint runs in FastAPI's worker pool, so a bounded teardown
        # cannot block the event loop or hide a second red-stop request.
        return resolved_supervisor.emergency_stop()

    @app.post("/api/control/open-tool")
    async def open_tool(payload: OpenToolRequest) -> dict[str, Any]:
        try:
            return resolved_supervisor.open_tool(payload.tool)
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/control/close-tool")
    async def close_tool(payload: CloseToolRequest) -> dict[str, Any]:
        return resolved_supervisor.close_tools(payload.tool)

    @app.post("/api/control/real-mode")
    async def configure_real_mode(payload: RealModeRequest) -> dict[str, Any]:
        try:
            return resolved_supervisor.configure_real_mode(
                mode=payload.mode,
                confirm_physical_presence=payload.confirm_physical_presence,
                map_validated=payload.map_validated,
                allow_full=payload.allow_full,
            )
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/control/processes")
    async def processes() -> dict[str, Any]:
        return resolved_supervisor.process_snapshot()

    @app.get("/api/control/resources")
    async def resources() -> dict[str, Any]:
        return _sanitize_resource_snapshot(resolved_supervisor.resources_snapshot())

    @app.post("/api/control/rosbag/start")
    async def start_rosbag(payload: RosbagStartRequest) -> dict[str, Any]:
        try:
            return resolved_supervisor.start_rosbag(
                preset=payload.preset, label=payload.label
            )
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/control/rosbag/stop")
    async def stop_rosbag() -> dict[str, Any]:
        return resolved_supervisor.stop_rosbag()

    @app.get("/api/control/logs")
    async def logs() -> dict[str, Any]:
        runs_dir = resolved_supervisor.runs_dir
        entries = []
        for path in sorted(runs_dir.glob("*"), reverse=True)[:30]:
            if path.is_dir():
                entries.append(
                    {
                        "run": path.name,
                        "files": [
                            {"name": file.name, "path": str(file)}
                            for file in sorted(path.glob("*.log"))
                        ],
                    }
                )
        return {"runs": entries}

    @app.get("/api/control/diagnostics")
    async def diagnostics() -> dict[str, Any]:
        return resolved_supervisor.diagnostics_snapshot()

    @app.get("/api/control/contracts")
    async def contracts() -> dict[str, Any]:
        return resolved_supervisor.contract_snapshot()

    @app.post("/api/control/tests/run")
    async def run_test(payload: RunTestRequest) -> dict[str, Any]:
        try:
            return resolved_supervisor.run_test(payload.test)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/control/evidence/export")
    async def export_evidence(
        payload: EvidenceExportRequest | None = None,
    ) -> dict[str, Any]:
        request = payload or EvidenceExportRequest()
        return resolved_supervisor.export_evidence(
            tests=request.tests,
            include_diagnostics=request.include_diagnostics,
        )

    @app.get("/api/control/evidence/file")
    async def evidence_file(path: EvidenceFilePath) -> FileResponse:
        try:
            resolved = resolved_supervisor.resolve_evidence_file(path)
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=404, detail="Archivo de evidencia no encontrado"
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return FileResponse(resolved)

    return app


app = (
    None if os.environ.get("TFG_CONTROL_CENTER_NO_IMPORT_APP") == "1" else create_app()
)
