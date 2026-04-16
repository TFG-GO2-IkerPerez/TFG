from dataclasses import replace
import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient
from voice_gateway.app import create_app
from voice_gateway.activity_store import ActivityStore
from voice_gateway.config import get_settings


def build_test_client(tmp_path: Path) -> TestClient:
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
    )
    return TestClient(create_app(settings))


def test_health_endpoint(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/api/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["transcriber"] == "mock"
    assert payload["mode"] == "mock_runtime"
    assert payload["run_id"].startswith("run-")


def test_favicon_endpoint(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/favicon.ico")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")


def test_home_page_contains_primary_controls(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.get("/")

    assert response.status_code == 200
    html = response.text
    assert "Go2W + D1" in html
    assert "Mantener para hablar" in html
    assert "Modo rapido" in html
    assert "quick-category-base" in html


def test_text_command_flow(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/text-command",
        json={
            "text": "robot, avanza medio metro",
            "auto_confirm": False,
            "source": "test",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["command"]["action"] == "move_forward"
    assert payload["outcome"]["requires_confirmation"] is False
    assert payload["outcome"]["executed"] is True

    activity_response = client.get("/api/activity/recent?limit=2")
    assert activity_response.status_code == 200
    activity_payload = activity_response.json()
    assert len(activity_payload["items"]) == 1
    assert activity_payload["items"][0]["input_type"] == "text"
    assert activity_payload["items"][0]["audio_url"] is None
    assert activity_payload["items"][0]["run_id"].startswith("run-")
    assert activity_payload["items"][0]["command_id"].startswith("cmd-")
    assert activity_payload["items"][0]["mode"] == "mock_runtime"
    assert activity_payload["items"][0]["durations"]["total_seconds"] >= 0.0


def test_audio_command_requires_confirmation_for_arm(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/audio-command",
        data={"mock_transcript": "abre pinza", "auto_confirm": "false"},
        files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["transcription"]["backend"] == "mock"
    assert payload["command"]["action"] == "gripper_open"
    assert payload["outcome"]["requires_confirmation"] is True
    assert payload["outcome"]["executed"] is False

    activity_response = client.get("/api/activity/recent?limit=2")
    assert activity_response.status_code == 200
    activity_payload = activity_response.json()
    assert len(activity_payload["items"]) == 1
    recent = activity_payload["items"][0]
    assert recent["input_type"] == "audio"
    assert recent["audio_url"] is not None
    audio_response = client.get(recent["audio_url"])
    assert audio_response.status_code == 200
    assert audio_response.content == b"fake-audio"

def test_activity_store_rejects_path_traversal_event_id(tmp_path: Path) -> None:
    store = ActivityStore(tmp_path / "voice_gateway_activity")

    assert store.get_event("../outside") is None


def test_activity_audio_endpoint_rejects_malicious_audio_path(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)
    activity_root = tmp_path / "voice_gateway_activity"
    events_dir = activity_root / "events"
    events_dir.mkdir(parents=True, exist_ok=True)

    event_id = "20260415T120000000000Z-deadbeef"
    (events_dir / f"{event_id}.json").write_text(
        json.dumps(
            {
                "event_id": event_id,
                "timestamp_utc": "2026-04-15T12:00:00Z",
                "input_type": "audio",
                "source": "test",
                "auto_confirm": False,
                "audio_file": "../escape.webm",
            }
        ),
        encoding="utf-8",
    )

    response = client.get(f"/api/activity/audio/{event_id}")

    assert response.status_code == 404


def test_metrics_and_diagnostics_endpoints(tmp_path: Path) -> None:
    client = build_test_client(tmp_path)

    response = client.post(
        "/api/text-command",
        json={
            "text": "robot para",
            "auto_confirm": False,
            "source": "test_metrics",
        },
    )

    assert response.status_code == 200

    metrics_response = client.get("/api/metrics")
    assert metrics_response.status_code == 200
    metrics_payload = metrics_response.json()
    assert metrics_payload["totals"]["commands"] == 1
    assert metrics_payload["by_source"]["test_metrics"] == 1
    assert metrics_payload["by_action"]["stop"] == 1
    assert metrics_payload["mode"] == "mock_runtime"

    summary_response = client.get("/api/diagnostics/summary")
    assert summary_response.status_code == 200
    summary_payload = summary_response.json()
    assert summary_payload["run_id"].startswith("run-")
    assert summary_payload["paths"]["diagnostics_root"].endswith("diagnostics")
    assert summary_payload["artifacts"]["recent_activity_count"] == 1
    assert summary_payload["artifacts"]["bundle_latest_exists"] is False

    bundle_response = client.get("/api/diagnostics/bundle/latest")
    assert bundle_response.status_code == 404
