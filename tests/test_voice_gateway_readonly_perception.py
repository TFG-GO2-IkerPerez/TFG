from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

import voice_gateway.app as gateway_app
from voice_gateway.config import get_settings


class _InventoryMonitor:
    instances: list[_InventoryMonitor] = []

    def __init__(self, store: Any) -> None:
        self.store = store
        self.available = False
        self.error = None
        self.started = False
        self.stopped = False
        self.instances.append(self)

    def start(self) -> None:
        self.started = True
        self.available = True
        self.store.update(
            {
                "schema": "tfg.perception.inventory.v1",
                "source": "readonly_ros_monitor_test",
                "updated_at": "2026-07-14T10:00:00+00:00",
                "detections": [
                    {
                        "object_id": "bottle_green_1",
                        "object_class": "bottle",
                        "color": "green",
                        "confidence": 0.91,
                    }
                ],
            }
        )

    def stop(self) -> None:
        self.stopped = True


class _HealthMonitor:
    instances: list[_HealthMonitor] = []

    def __init__(self, store: Any) -> None:
        self.store = store
        self.available = False
        self.error = None
        self.started = False
        self.stopped = False
        self.instances.append(self)

    def start(self) -> None:
        self.started = True
        self.available = True
        self.store.update(
            {
                "schema": "tfg.perception.health.v1",
                "state": "degraded",
                "perception_not_ready": True,
                "motion_target_ready": False,
                "reasons": ["2D read-only; sin calibracion espacial medida."],
            }
        )

    def stop(self) -> None:
        self.stopped = True


def test_readonly_perception_monitors_feed_inventory_without_command_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _InventoryMonitor.instances.clear()
    _HealthMonitor.instances.clear()

    class ForbiddenRosCommandClient:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            raise AssertionError("read-only mode must not create a ROS command client")

    monkeypatch.setattr(gateway_app, "PerceptionInventoryMonitor", _InventoryMonitor)
    monkeypatch.setattr(gateway_app, "PerceptionHealthMonitor", _HealthMonitor)
    monkeypatch.setattr(gateway_app, "RosOrchestratorClient", ForbiddenRosCommandClient)

    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        monitor_ros_perception=True,
        command_log_path=tmp_path / "command_log.jsonl",
        activity_root=tmp_path / "activity",
        diagnostics_root=tmp_path / "diagnostics",
    )
    app = gateway_app.create_app(settings)

    async def exercise() -> tuple[dict[str, object], dict[str, object]]:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                inventory = (await client.get("/api/perception/inventory")).json()
                health = (await client.get("/api/health")).json()
                return inventory, health

    inventory, health = asyncio.run(exercise())

    assert app.state.ros_client is None
    assert app.state.runtime_action_monitor is None
    assert app.state.motion_safety_monitor is None
    assert app.state.go2_bridge_monitor is None
    assert inventory["inventory"]["source"] == "readonly_ros_monitor_test"
    assert inventory["inventory"]["detection_count"] == 1
    assert inventory["health"]["state"] == "degraded"
    assert inventory["monitor_available"] is True
    assert inventory["health_monitor_available"] is True
    assert health["ros_orchestrator"] is False
    assert health["ros_command_client_available"] is False
    assert health["ros_perception_monitoring"] is True
    assert _InventoryMonitor.instances[0].started is True
    assert _InventoryMonitor.instances[0].stopped is True
    assert _HealthMonitor.instances[0].started is True
    assert _HealthMonitor.instances[0].stopped is True


def test_perception_monitor_setting_is_independent_from_orchestrator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOICE_GATEWAY_USE_ROS_ORCHESTRATOR", "0")
    monkeypatch.setenv("VOICE_GATEWAY_MONITOR_ROS_PERCEPTION", "1")

    settings = get_settings()

    assert settings.use_ros_orchestrator is False
    assert settings.monitor_ros_perception is True
