from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests.asgi_client import ASGISyncClient as TestClient

from voice_gateway.app import create_app
from voice_gateway.config import get_settings
from voice_gateway.perception_events import normalize_inventory
from voice_gateway.scan_first import (
    ScanReviewStore,
    inventory_age_seconds,
    inventory_evidence_id,
    scan_gate_decision,
)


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


def _semantic_ground_truth_inventory() -> dict[str, object]:
    return {
        "scenario": "lab_discovery",
        "mode": "semantic_inventory",
        "source": "semantic_discovery_ground_truth",
        "requires_real_perception_replacement": True,
        "detections": [
            {
                "object_id": "box_blue_1",
                "object_class": "box",
                "color": "blue",
                "confidence": 0.99,
                "validated": True,
                "motion_target_ready": True,
                "x_m": 1.2,
                "y_m": -0.1,
                "approach_goal": {"x_m": 0.7, "y_m": -0.05, "yaw_deg": 0.0},
            }
        ],
    }


def _ready_health(profile: str = "HARDWARE_MICRO_LAB") -> dict[str, object]:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "schema": "tfg.perception.health.v1",
        "updated_at": now,
        "received_at": now,
        "profile": profile,
        "state": "ready",
        "motion_target_ready": True,
        "perception_not_ready": False,
        "reasons": [],
    }


def _complete_hardware_scan(
    client: TestClient,
    *,
    action_id: str = "hardware-scan-1",
    command_id: str = "hardware-scan-command-1",
) -> None:
    event = client.app.state.runtime_action_store.update(
        {
            "action_id": action_id,
            "command_id": command_id,
            "action": "explore_environment",
            "target": "environment",
            "phase": "completed",
            "message": "Reconocimiento 360 completado.",
        }
    )
    assert event is not None


def test_inventory_age_is_fail_closed_for_invalid_timestamp() -> None:
    assert inventory_age_seconds({}) is None
    assert inventory_age_seconds({"updated_at": "not-a-date"}) is None


def test_inventory_age_is_fail_closed_for_timestamp_far_in_future() -> None:
    now = datetime(2026, 7, 14, 10, 0, 0, tzinfo=timezone.utc)

    assert (
        inventory_age_seconds({"updated_at": "2026-07-14T10:00:02+00:00"}, now=now)
        is None
    )
    assert (
        inventory_age_seconds(
            {"updated_at": "2026-07-14T10:00:00.500000+00:00"}, now=now
        )
        == 0.0
    )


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


def test_hardware_dialogue_status_bypasses_scan_gate_with_enum_action(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_SAFE_LAB")
    client = _client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "diagnostico", "session_id": "hardware-status"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["command"]["action"] == "report_status"
    assert payload["safety"]["allowed"] is True
    assert payload["blocked"] is False
    assert payload.get("scan_gate", {}).get("allowed", True) is True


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


def test_inventory_evidence_is_order_independent_and_invalidates_material_change() -> (
    None
):
    inventory = normalize_inventory(_localized_inventory())
    inventory["updated_at"] = "2026-07-16T10:00:00+00:00"
    second = dict(inventory["detections"][0])
    second["object_id"] = "ball_orange_2"
    second["x_m"] = 1.5
    inventory["detections"].append(second)
    reordered = {**inventory, "detections": list(reversed(inventory["detections"]))}

    evidence_id = inventory_evidence_id(inventory)
    assert evidence_id is not None
    assert inventory_evidence_id(reordered) == evidence_id

    review = ScanReviewStore()
    review.review(
        scan_coverage_complete=True,
        operator_accepted=True,
        inventory_updated_at=str(inventory["updated_at"]),
        inventory_evidence_id=evidence_id,
    )
    assert review.invalidate_if_inventory_changed(reordered)["must_rescan"] is False

    changed = {
        **inventory,
        "detections": [dict(item) for item in inventory["detections"]],
    }
    changed["detections"][0]["x_m"] = 0.4
    invalidated = review.invalidate_if_inventory_changed(changed)
    assert invalidated["must_rescan"] is True
    assert "contenido o la revision" in invalidated["reason"]


def test_simulation_blocks_unversioned_inventory_change_until_new_revision(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    client = _client(tmp_path)
    first = _localized_inventory()
    first["updated_at"] = datetime.now(timezone.utc).isoformat()
    client.app.state.perception_inventory_store.update(first)
    assert (
        client.get("/api/perception/inventory").json()["scan_gate"]["scan_ready"]
        is True
    )

    changed = _localized_inventory()
    changed["updated_at"] = first["updated_at"]
    changed["detections"][0]["x_m"] = 0.3
    client.app.state.perception_inventory_store.update(changed)

    blocked_payload = client.get("/api/perception/inventory").json()
    assert blocked_payload["scan_gate"]["scan_ready"] is False
    assert blocked_payload["scan_gate"]["inventory_change"]["must_rescan"] is True
    blocked = client.post(
        "/api/text-command",
        json={"text": "robot, busca la pelota naranja", "auto_confirm": True},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "scan_first_blocked"

    rescanned = _localized_inventory()
    rescanned["updated_at"] = (
        datetime.fromisoformat(str(first["updated_at"])) + timedelta(microseconds=1)
    ).isoformat()
    client.app.state.perception_inventory_store.update(rescanned)
    assert (
        client.get("/api/perception/inventory").json()["scan_gate"]["scan_ready"]
        is True
    )


def test_ambiguous_simulation_target_remains_non_actuating(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    client = _client(tmp_path)
    inventory = _localized_inventory()
    inventory["updated_at"] = datetime.now(timezone.utc).isoformat()
    duplicate = dict(inventory["detections"][0])
    duplicate.update({"object_id": "ball_orange_2", "x_m": 1.6, "y_m": -0.2})
    inventory["detections"].append(duplicate)
    client.app.state.perception_inventory_store.update(inventory)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, acercate a la pelota", "session_id": "ambiguous-scan"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_node"] == "clarifying_object"
    assert payload["execution_ready"] is False
    assert payload["command"] is None


def test_simulation_rescan_invalidates_old_revision_until_success(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    client = _client(tmp_path)
    first_inventory = _localized_inventory()
    first_inventory["updated_at"] = datetime.now(timezone.utc).isoformat()
    client.app.state.perception_inventory_store.update(first_inventory)

    ready = client.get("/api/perception/inventory").json()
    first_revision = ready["inventory"]["updated_at"]
    assert ready["scan_gate"]["scan_ready"] is True

    rescan = client.post(
        "/api/text-command",
        json={
            "text": "robot, explora el laboratorio",
            "auto_confirm": True,
            "source": "test_rescan",
        },
    )
    assert rescan.status_code == 200
    assert rescan.json()["command"]["action"] == "explore_environment"

    invalidated_payload = client.get("/api/perception/inventory").json()
    invalidated = invalidated_payload["inventory"]
    invalidated_revision = invalidated["updated_at"]
    assert invalidated_revision != first_revision
    assert invalidated["available"] is False
    assert invalidated["detections"] == []
    assert invalidated_payload["scan_gate"]["scan_ready"] is False

    blocked = client.post(
        "/api/text-command",
        json={
            "text": "robot, busca la pelota naranja",
            "auto_confirm": True,
            "parameter_overrides": {"object_id": "ball_orange_1"},
            "source": "test_rescan",
        },
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "scan_first_blocked"

    graph_blocked = client.post(
        "/api/dialogue-turn",
        json={
            "text": "robot, acercate a la pelota naranja",
            "session_id": "simulation-rescan-graph",
            "source": "test_rescan",
        },
    )
    assert graph_blocked.status_code == 200
    assert graph_blocked.json()["execution_ready"] is False
    assert graph_blocked.json()["blocked"] is True

    rescanned_inventory = _localized_inventory()
    rescanned_inventory["updated_at"] = (
        datetime.fromisoformat(invalidated_revision) + timedelta(microseconds=1)
    ).isoformat()
    client.app.state.perception_inventory_store.update(rescanned_inventory)

    rescanned = client.get("/api/perception/inventory").json()
    assert rescanned["inventory"]["updated_at"] not in {
        first_revision,
        invalidated_revision,
    }
    assert rescanned["scan_gate"]["scan_ready"] is True

    allowed = client.post(
        "/api/text-command",
        json={
            "text": "robot, busca la pelota naranja",
            "auto_confirm": True,
            "parameter_overrides": {"object_id": "ball_orange_1"},
            "source": "test_rescan",
        },
    )
    assert allowed.status_code == 200
    assert allowed.json()["command"]["parameters"]["object_id"] == "ball_orange_1"
    assert allowed.json()["outcome"]["executed"] is True


def test_hardware_requires_health_and_explicit_scan_review(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    monkeypatch.setenv("TFG_SCAN_FIRST_REQUIRED", "1")
    client = _client(tmp_path)
    client.app.state.perception_inventory_store.update(_localized_inventory())
    client.app.state.perception_health_store.update(_ready_health())
    _complete_hardware_scan(client)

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
    assert accepted.json()["server_evidence"]["action_id"] == "hardware-scan-1"
    assert (
        accepted.json()["server_evidence"]["inventory_revision"]
        == accepted.json()["review"]["inventory_updated_at"]
    )
    inventory = client.get("/api/perception/inventory").json()["inventory"]
    assert inventory["detections"][0]["motion_target_ready"] is True
    assert inventory["summary"]["motion_ready_count"] == 1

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


def test_hardware_inventory_revision_invalidates_review_for_all_gateway_paths(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    monkeypatch.setenv("TFG_SCAN_FIRST_REQUIRED", "1")
    client = _client(tmp_path)
    first_inventory = _localized_inventory()
    first_inventory["updated_at"] = datetime.now(timezone.utc).isoformat()
    client.app.state.perception_inventory_store.update(first_inventory)
    client.app.state.perception_health_store.update(_ready_health())
    _complete_hardware_scan(client)

    accepted = client.post(
        "/api/perception/scan-review",
        json={
            "scan_coverage_complete": True,
            "operator_accepted": True,
            "reason": "Inventario A revisado.",
        },
    )
    assert accepted.status_code == 200
    reviewed_revision = accepted.json()["review"]["inventory_updated_at"]
    assert accepted.json()["scan_gate"]["scan_ready"] is True

    second_inventory = _localized_inventory()
    second_inventory["updated_at"] = datetime.now(timezone.utc).isoformat()
    assert second_inventory["updated_at"] != reviewed_revision
    client.app.state.perception_inventory_store.update(second_inventory)

    inventory_payload = client.get("/api/perception/inventory").json()
    assert inventory_payload["scan_gate"]["scan_ready"] is False
    assert inventory_payload["scan_gate"]["review"]["must_rescan"] is True
    assert (
        inventory_payload["scan_gate"]["review"]["inventory_updated_at"]
        == reviewed_revision
    )

    text = client.post(
        "/api/text-command",
        json={
            "text": "robot, busca la pelota naranja",
            "auto_confirm": True,
            "source": "test",
        },
    )
    assert text.status_code == 409
    assert text.json()["detail"]["code"] == "scan_first_blocked"

    audio = client.post(
        "/api/audio-command",
        data={
            "mock_transcript": "robot, busca la pelota naranja",
            "auto_confirm": "true",
        },
        files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
    )
    assert audio.status_code == 409
    assert audio.json()["detail"]["code"] == "scan_first_blocked"


def test_hardware_inventory_content_change_with_same_revision_invalidates_review(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    monkeypatch.setenv("TFG_SCAN_FIRST_REQUIRED", "1")
    client = _client(tmp_path)
    inventory = _localized_inventory()
    inventory["updated_at"] = datetime.now(timezone.utc).isoformat()
    client.app.state.perception_inventory_store.update(inventory)
    client.app.state.perception_health_store.update(_ready_health())
    _complete_hardware_scan(client)
    accepted = client.post(
        "/api/perception/scan-review",
        json={"scan_coverage_complete": True, "operator_accepted": True},
    )
    assert accepted.status_code == 200
    reviewed_evidence = accepted.json()["review"]["inventory_evidence_id"]

    changed = _localized_inventory()
    changed["updated_at"] = inventory["updated_at"]
    changed["detections"][0]["x_m"] = 0.2
    client.app.state.perception_inventory_store.update(changed)

    payload = client.get("/api/perception/inventory").json()
    assert payload["scan_gate"]["scan_ready"] is False
    assert payload["scan_gate"]["review"]["must_rescan"] is True
    assert payload["scan_gate"]["review"]["inventory_evidence_id"] == reviewed_evidence
    blocked = client.post(
        "/api/text-command",
        json={"text": "robot, busca la pelota naranja", "auto_confirm": True},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "scan_first_blocked"


def test_hardware_semantic_ground_truth_never_opens_scan_gate(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    monkeypatch.setenv("TFG_SCAN_FIRST_REQUIRED", "1")
    client = _client(tmp_path)
    client.app.state.perception_inventory_store.update(
        _semantic_ground_truth_inventory()
    )
    client.app.state.perception_health_store.update(_ready_health())
    _complete_hardware_scan(client)

    accepted = client.post(
        "/api/perception/scan-review",
        json={
            "scan_coverage_complete": True,
            "operator_accepted": True,
            "reason": "Payload simulado reproducido en perfil hardware.",
        },
    )

    assert accepted.status_code == 200
    payload = client.get("/api/perception/inventory").json()
    inventory = payload["inventory"]
    scan_gate = payload["scan_gate"]
    assert inventory["detection_count"] == 1
    assert inventory["detections"][0]["object_id"] == "box_blue_1"
    assert inventory["detections"][0]["motion_target_ready"] is False
    assert inventory["summary"]["motion_ready_count"] == 0
    assert scan_gate["allowed"] is False
    assert scan_gate["scan_ready"] is False
    assert "requires_real_perception_replacement=true" in scan_gate["reason"]


def test_hardware_scan_review_does_not_trust_ui_evidence_without_runtime(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    client = _client(tmp_path)
    client.app.state.perception_inventory_store.update(_localized_inventory())
    client.app.state.perception_health_store.update(_ready_health())

    response = client.post(
        "/api/perception/scan-review",
        json={
            "scan_coverage_complete": True,
            "operator_accepted": True,
            "reason": (
                "Evidencia: action_id=inventado; action_updated_at=ahora; "
                "inventory_revision=inventada."
            ),
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "scan_review_runtime_not_completed"


def test_hardware_scan_review_requires_correlated_action_id(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    client = _client(tmp_path)
    client.app.state.perception_inventory_store.update(_localized_inventory())
    client.app.state.perception_health_store.update(_ready_health())
    _complete_hardware_scan(
        client,
        action_id="none",
        command_id="correlated-command-only",
    )

    response = client.post(
        "/api/perception/scan-review",
        json={"scan_coverage_complete": True, "operator_accepted": True},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "scan_review_uncorrelated_action"


def test_hardware_scan_review_requires_available_inventory(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    client = _client(tmp_path)
    client.app.state.perception_health_store.update(_ready_health())
    _complete_hardware_scan(client)

    response = client.post(
        "/api/perception/scan-review",
        json={"scan_coverage_complete": True, "operator_accepted": True},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "scan_review_inventory_unavailable"


def test_hardware_scan_review_requires_fresh_health(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_SIM_SCENARIO", "lab_discovery")
    client = _client(tmp_path)
    client.app.state.perception_inventory_store.update(_localized_inventory())
    stale_health = _ready_health()
    stale_health["updated_at"] = (
        datetime.now(timezone.utc) - timedelta(seconds=10)
    ).isoformat()
    client.app.state.perception_health_store.update(stale_health)
    _complete_hardware_scan(client)

    response = client.post(
        "/api/perception/scan-review",
        json={"scan_coverage_complete": True, "operator_accepted": True},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "scan_review_perception_unhealthy"


def test_hardware_recomputes_spoofable_summary_and_blocks_unknown_source() -> None:
    inventory = normalize_inventory(
        {
            "source": "visual_pose_guess",
            "detections": [
                {
                    "object_id": "bottle_green_1",
                    "confidence": 0.99,
                    "validated": True,
                    "motion_target_ready": True,
                    "x_m": 1.0,
                    "y_m": 0.1,
                }
            ],
        }
    )
    inventory["summary"]["motion_ready_count"] = 999

    decision = scan_gate_decision(
        "approach_marker",
        inventory=inventory,
        health=_ready_health(),
        target_mode="HARDWARE_MICRO_LAB",
        scenario="lab_discovery",
        scan_coverage_complete=True,
        operator_accepted=True,
    )

    assert decision is not None
    assert decision.allowed is False
    assert decision.scan_ready is False
    assert "visual_pose_guess" in decision.reason
    assert "no es fiable" in decision.reason
