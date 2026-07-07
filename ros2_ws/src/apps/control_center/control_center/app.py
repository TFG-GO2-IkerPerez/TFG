from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .supervisor import ControlCenterSupervisor, DEFAULT_PRODUCT_SCENARIO

EvidenceFilePath = Annotated[str, Query(..., min_length=1)]


class SimulationStartRequest(BaseModel):
    scenario: str = DEFAULT_PRODUCT_SCENARIO
    backend: str = "whisper"
    visualizers: bool = True
    rebuild_gateway: bool = False
    force_stop_existing: bool = True


class RealSafeStartRequest(BaseModel):
    backend: str = "whisper"
    interface: str = "enp2s0"
    visualizers: bool = True
    run_preflight: bool = True
    force_stop_existing: bool = True


class OpenToolRequest(BaseModel):
    tool: str


class CloseToolRequest(BaseModel):
    tool: str | None = None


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
    ros_domain_id: str | None = None
    rmw_implementation: str | None = None
    ros_localhost_only: str | None = None
    target_mode: str | None = None
    default_scenario: str | None = None
    default_backend: str | None = None
    go2_interface: str | None = None


class RosbagStartRequest(BaseModel):
    preset: str = "simulation_core"
    label: str = "control-center"


def create_app(supervisor: ControlCenterSupervisor | None = None) -> FastAPI:
    resolved_supervisor = supervisor or ControlCenterSupervisor()
    app = FastAPI(title="TFG Control Center", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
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
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "repo_root": str(resolved_supervisor.repo_root),
            "control_url": "http://127.0.0.1:8010/control",
        }

    @app.get("/api/control/state")
    async def state() -> dict[str, Any]:
        return resolved_supervisor.state()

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
            )
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/control/stop")
    async def stop() -> dict[str, Any]:
        return resolved_supervisor.stop_runtime()

    @app.post("/api/control/emergency-stop")
    async def emergency_stop() -> dict[str, Any]:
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
        return resolved_supervisor.resources_snapshot()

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
