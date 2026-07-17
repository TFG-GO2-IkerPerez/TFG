#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

export TFG_REPO_ROOT="$repo_root"
export TFG_TARGET_MODE="${TFG_TARGET_MODE:-SIMULATION}"
export TFG_SIM_SCENARIO="${TFG_SIM_SCENARIO:-lab_discovery}"
export PYTHONPATH="$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

"$python_bin" -m pytest -q tests/test_perception_inventory_gateway_contract.py

"$python_bin" - <<'PY'
from __future__ import annotations

import os
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from tests.asgi_client import ASGISyncClient
from voice_gateway.app import create_app
from voice_gateway.config import get_settings


def fail(message: str) -> None:
    raise SystemExit(f"[FAIL] {message}")


smoke_root = Path(os.getenv("TMPDIR", "/tmp")) / "tfg_perception_inventory_smoke"
settings = replace(
    get_settings(),
    transcriber_backend="mock",
    use_ros_orchestrator=False,
    command_log_path=smoke_root / "command_log.jsonl",
    activity_root=smoke_root / "activity",
    diagnostics_root=smoke_root / "diagnostics",
)
client = ASGISyncClient(create_app(settings))
client.app.state.perception_inventory_store.update(
    {
        "scenario": "lab_discovery",
        "mode": "smoke_inventory",
        "source": "camera_2d",
        "detections": [
            {
                "object_id": "ball_orange_1",
                "label": "Pelota naranja",
                "object_class": "ball",
                "color": "orange",
                "source": "lidar_fusion",
                "confidence": 0.91,
                "x_m": 1.0,
                "y_m": 0.2,
                "distance_m": 1.02,
                "bearing_deg": 11.0,
                "approach_goal": {"x_m": 0.6, "y_m": 0.1, "yaw_deg": 5.0},
            },
            {
                "object_id": "bottle_green_1",
                "label": "Botella verde visual",
                "object_class": "bottle",
                "color": "green",
                "source": "camera_2d",
                "confidence": 0.88,
                "distance_m": 1.6,
                "bearing_deg": -18.0,
            },
        ],
    }
)
client.app.state.perception_health_store.update(
    {
        "schema": "tfg.perception.health.v1",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "profile": "SIMULATION",
        "state": "ready",
        "motion_target_ready": True,
        "perception_not_ready": False,
        "reasons": [],
        "signals": {"model_loaded": True, "detector_alive": True},
    }
)

inventory_response = client.get("/api/perception/inventory")
if inventory_response.status_code != 200:
    fail(f"/api/perception/inventory devolvio {inventory_response.status_code}")
payload = inventory_response.json()
if payload.get("topic") != "/tfg/perception/detections":
    fail(f"topic inesperado: {payload.get('topic')}")
if payload.get("health_topic") != "/tfg/perception/health":
    fail(f"health_topic inesperado: {payload.get('health_topic')}")
health = payload.get("health") or {}
if health.get("schema") != "tfg.perception.health.v1":
    fail(f"schema health inesperado: {health.get('schema')}")
if health.get("profile") != "SIMULATION" or health.get("valid") is not True:
    fail(f"health sintetico no valido para SIMULATION: {health}")
if health.get("motion_target_ready") is not True:
    fail(f"health sintetico no quedo ready: {health}")

inventory = payload.get("inventory") or {}
detections = {
    item.get("object_id"): item
    for item in inventory.get("detections", [])
    if isinstance(item, dict)
}
ball = detections.get("ball_orange_1")
bottle = detections.get("bottle_green_1")
if not ball or not bottle:
    fail(f"detecciones esperadas no disponibles: {sorted(detections)}")
if ball.get("motion_target_ready") is not True:
    fail(f"pelota con lidar_fusion debe ser objetivo movible: {ball}")
if ball.get("spatial_validation", {}).get("modality") != "lidar":
    fail(f"pelota debe quedar validada por lidar: {ball.get('spatial_validation')}")
if bottle.get("motion_target_ready") is not False:
    fail(f"botella visual-only no puede ser objetivo movible: {bottle}")
if bottle.get("spatial_validation", {}).get("status") == "validated":
    fail(f"botella visual-only no debe quedar validada: {bottle.get('spatial_validation')}")
summary = inventory.get("summary") or {}
if summary.get("motion_ready_count") != 1:
    fail(f"motion_ready_count inesperado: {summary}")

scan_gate = payload.get("scan_gate") or {}
if scan_gate.get("enabled") is not True:
    fail(f"scan_gate no habilitado para lab_discovery: {scan_gate}")
if scan_gate.get("scan_ready") is not True:
    fail(f"inventario sim localizado debe abrir el gate: {scan_gate}")

environment_response = client.get("/api/environment")
if environment_response.status_code != 200:
    fail(f"/api/environment devolvio {environment_response.status_code}")
environment = environment_response.json()
zones = {
    item.get("name"): item
    for item in environment.get("known_zones", [])
    if isinstance(item, dict)
}
if zones.get("ball_orange_1", {}).get("motion_target_ready") is not True:
    fail("la pelota validada no se propago al entorno como movible")
if zones.get("bottle_green_1", {}).get("motion_target_ready") is not False:
    fail("la botella visual-only no debe propagarse como movible")

print("[PASS] canonical inventory+health: lidar ready, visual-only blocked")
PY

echo "[PASS] perception inventory spatial contract validated"
