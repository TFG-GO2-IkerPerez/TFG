from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from tests.asgi_client import ASGISyncClient as TestClient

from voice_gateway.app import create_app
from voice_gateway.config import get_settings
from voice_gateway.scan_first import inventory_age_seconds, scan_gate_decision


def _client(tmp_path: Path) -> TestClient:
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "activity",
        diagnostics_root=tmp_path / "diagnostics",
    )
    return TestClient(create_app(settings))


def _localized_inventory() -> dict[str, object]:
    return {
        "scenario": "lab_discovery",
        "mode": "localized_3d",
        "source": "lidar_fusion",
        "detections": [
            {
                "object_id": "ball_orange_1",
                "object_class": "ball",
                "color": "orange",
                "confidence": 0.95,
                "validated": True,
                "x_m": 1.0,
                "y_m": 0.2,
                "approach_goal": {"x_m": 0.45, "y_m": 0.1, "yaw_deg": 10.0},
            }
        ],
    }


def test_inventory_age_is_fail_closed_for_invalid_timestamp() -> None:
    assert inventory_age_seconds({}) is None
    assert inventory_age_seconds({"updated_at": "not-a-date"}) is None


def test_known_map_does_not_require_scan_first() -> None:
    decision = scan_gate_decision(
        "go_to_pose",
        inventory={},
        health={},
        target_mode="SIMULATION",
        scenario="lab_semantic",
    )
    assert decision is None


def test_lab_discovery_blocks_object_command_before_scan(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    client = _client(tmp_path)

    response = client.post(
        "/api/text-command",
        json={
            "text": "robot, busca la pelota naranja",
            "auto_confirm": True,
            "source": "test",
        },
    )

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "scan_first_blocked"
    assert detail["suggested_action"] == "explore_environment"
    assert detail["phase"] == "needs_scan"

    status = client.post(
        "/api/text-command",
        json={"text": "robot, estado", "auto_confirm": True, "source": "test"},
    )
    assert status.status_code == 200


def test_audio_command_blocks_object_command_before_scan(
    tmp_path: Path, monkeypatch
) -> None:
    # La VOZ no puede esquivar el barrido: /api/audio-command aplica la MISMA puerta
    # scan-first que /api/text-command. Regresion del bypass critico de voz.
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    client = _client(tmp_path)

    blocked = client.post(
        "/api/audio-command",
        data={
            "mock_transcript": "robot, busca la pelota naranja",
            "auto_confirm": "true",
        },
        files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
    )

    assert blocked.status_code == 409
    detail = blocked.json()["detail"]
    assert detail["code"] == "scan_first_blocked"
    assert detail["suggested_action"] == "explore_environment"

    # Una orden de estado por voz no depende del barrido: sigue permitida.
    status = client.post(
        "/api/audio-command",
        data={"mock_transcript": "robot, estado", "auto_confirm": "true"},
        files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
    )
    assert status.status_code == 200


def test_lab_discovery_inventory_opens_gateway_gate(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    client = _client(tmp_path)
    client.app.state.perception_inventory_store.update(_localized_inventory())

    payload = client.get("/api/perception/inventory").json()

    assert payload["scan_gate"]["enabled"] is True
    assert payload["scan_gate"]["scan_ready"] is True
    assert payload["scan_gate"]["phase"] == "environment_ready"


def test_hardware_requires_health_and_explicit_scan_review(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    monkeypatch.setenv("TFG_SCAN_FIRST_REQUIRED", "1")
    client = _client(tmp_path)
    client.app.state.perception_inventory_store.update(_localized_inventory())
    client.app.state.perception_health_store.update(
        {
            "schema": "tfg.perception.health.v1",
            "state": "ready",
            "motion_target_ready": True,
            "perception_not_ready": False,
            "reasons": [],
        }
    )

    before = client.get("/api/perception/inventory").json()["scan_gate"]
    assert before["scan_ready"] is False

    accepted = client.post(
        "/api/perception/scan-review",
        json={
            "scan_coverage_complete": True,
            "operator_accepted": True,
            "reason": "Cobertura y objetos revisados.",
        },
    )
    assert accepted.status_code == 200
    assert accepted.json()["scan_gate"]["scan_ready"] is True

    rejected = client.post(
        "/api/perception/scan-review",
        json={
            "scan_coverage_complete": False,
            "operator_accepted": False,
            "reason": "Falta cubrir el sector trasero.",
        },
    )
    assert rejected.status_code == 200
    assert rejected.json()["scan_gate"]["scan_ready"] is False
