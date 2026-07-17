from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")

from tests.asgi_client import ASGISyncClient as TestClient  # noqa: E402
from voice_gateway.app import create_app  # noqa: E402
from voice_gateway.config import get_settings  # noqa: E402


REPO_ROOT = Path(__file__).resolve().parents[1]
PLAYBOOK_PATH = REPO_ROOT / "config/hri/dialogue_playbooks.json"
GRAPH_PATH = REPO_ROOT / "config/hri/proactive_assistant_graph.json"


def build_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    profile: str,
) -> TestClient:
    if profile == "HARDWARE_SAFE_LAB":
        monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE")
        monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "0")
    else:
        monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
        monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "0")
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=10,
    )
    return TestClient(create_app(settings))


def load_playbooks() -> dict[str, Any]:
    return json.loads(PLAYBOOK_PATH.read_text(encoding="utf-8"))


def load_graph() -> dict[str, Any]:
    return json.loads(GRAPH_PATH.read_text(encoding="utf-8"))


def dialogue(client: TestClient, text: str, session_id: str) -> dict[str, Any]:
    response = client.post(
        "/api/dialogue-turn",
        json={"text": text, "session_id": session_id},
    )
    assert response.status_code == 200
    return response.json()


def assert_expectations(payload: dict[str, Any], expect: dict[str, Any]) -> None:
    direct_fields = {
        "graph_node",
        "formal_state",
        "blocked",
        "object_class",
        "candidate_action",
        "candidate_command_text",
        "contingency",
        "safety_lock",
    }
    for field in direct_fields:
        if field in expect:
            assert payload.get(field) == expect[field], (field, payload)

    if "command_action" in expect:
        command = payload.get("command")
        expected_action = expect["command_action"]
        if expected_action is None:
            assert command is None, payload
        else:
            assert command and command.get("action") == expected_action, payload

    if "safety_allowed" in expect:
        safety = payload.get("safety")
        assert safety and safety.get("allowed") is expect["safety_allowed"], payload

    if "safety_requires_confirmation" in expect:
        safety = payload.get("safety")
        assert (
            safety
            and safety.get("requires_confirmation")
            is expect["safety_requires_confirmation"]
        ), payload

    if "suggested_contains" in expect:
        assert expect["suggested_contains"] in payload.get("suggested_replies", [])

    if "next_option_contains" in expect:
        option_ids = {item.get("id") for item in payload.get("next_step_options", [])}
        assert expect["next_option_contains"] in option_ids, payload

    if "reason_contains" in expect:
        assert expect["reason_contains"] in str(payload.get("reason", "")).lower()

    if "spoken_contains" in expect:
        assert (
            expect["spoken_contains"] in str(payload.get("spoken_response", "")).lower()
        )

    if "object_allowed_contains" in expect:
        assert expect["object_allowed_contains"] in payload.get(
            "object_allowed_actions", []
        )

    if "object_blocked_contains" in expect:
        assert expect["object_blocked_contains"] in payload.get(
            "object_blocked_actions", []
        )


def test_dialogue_playbooks_are_well_formed() -> None:
    playbooks = load_playbooks()
    assert playbooks["version"] == "2026.07.hri-dialogue-playbooks-v4"
    scenario_ids = {scenario["id"] for scenario in playbooks["scenarios"]}
    assert {
        "capabilities_intro",
        "help_non_expert_entrypoints",
        "demo_start_entrypoints",
        "bottle_safe_context",
        "ball_soft_push_candidate",
        "marker_reference_safe",
        "marker_not_visible_contingency",
        "occupied_path_blocks_motion",
        "obstacle_inspection_readonly",
        "inspection_zone_navigation_candidate",
        "person_photo_requires_consent",
        "button_press_demo",
        "bottle_grasp_candidate",
        "guided_objects_route",
        "box_pick_is_blocked",
        "charging_station_requires_confirmation",
        "candidate_can_be_cancelled",
        "stop_command_is_always_available",
        "ambiguous_perception_requests_clarification",
        "hardware_safe_lab_keeps_motion_blocked",
        "emergency_lock_requires_reset",
    } <= scenario_ids
    for scenario in playbooks["scenarios"]:
        assert scenario["profile"] in {"SIMULATION", "HARDWARE_SAFE_LAB"}
        assert scenario["turns"]
        for turn in scenario["turns"]:
            assert turn["text"]
            assert turn["expect"]


def test_dialogue_playbooks_cover_all_declared_object_classes() -> None:
    playbooks = load_playbooks()
    graph = load_graph()
    declared_objects = set(graph["object_classes"])
    covered_objects = {
        str(turn["expect"]["object_class"])
        for scenario in playbooks["scenarios"]
        for turn in scenario["turns"]
        if "object_class" in turn["expect"]
    }

    assert declared_objects <= covered_objects


def test_dialogue_playbooks_cover_all_declared_contingencies() -> None:
    playbooks = load_playbooks()
    graph = load_graph()
    declared_contingencies = set(graph["contingencies"])
    covered_contingencies = {
        str(turn["expect"]["contingency"])
        for scenario in playbooks["scenarios"]
        for turn in scenario["turns"]
        if "contingency" in turn["expect"]
    }

    assert declared_contingencies <= covered_contingencies


@pytest.mark.parametrize(
    "scenario", load_playbooks()["scenarios"], ids=lambda s: s["id"]
)
def test_dialogue_playbooks_execute_against_gateway(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scenario: dict[str, Any],
) -> None:
    client = build_client(tmp_path, monkeypatch, profile=str(scenario["profile"]))
    session_id = f"playbook-{scenario['id']}"
    for turn in scenario["turns"]:
        payload = dialogue(client, str(turn["text"]), session_id)
        assert isinstance(payload.get("next_step_options"), list)
        assert_expectations(payload, turn["expect"])
