"""Simulation-only HRI authorization flow regression coverage."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from tests.asgi_client import ASGISyncClient  # noqa: E402
from intent_parser import RuleIntentParser  # noqa: E402
from safety_supervisor import SafetySupervisor  # noqa: E402
from voice_gateway.app import create_app  # noqa: E402
from voice_gateway.config import get_settings  # noqa: E402


def _client(tmp_path: Path) -> ASGISyncClient:
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        semantic_interpreter_backend="rules",
        semantic_interpreter_local_endpoint="",
        simulation_auto_execute_dialogue=True,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
    )
    client = ASGISyncClient(create_app(settings))
    client.app.state.perception_inventory_store.update(
        {
            "scenario": "lab_discovery",
            "mode": "localized_3d",
            "source": "simulation_authorization_test",
            "available": True,
            "detections": [
                {
                    "object_id": "ball_orange_1",
                    "object_class": "ball",
                    "color": "orange",
                    "confidence": 0.95,
                    "validated": True,
                    "localized": True,
                    "motion_target_ready": True,
                    "source": "depth_tf",
                    "distance_m": 1.2,
                    "bearing_deg": 8.0,
                    "approach_goal": {"x_m": 0.8, "y_m": 0.1, "yaw_deg": 5.0},
                },
                {
                    "object_id": "bottle_green_1",
                    "object_class": "bottle",
                    "color": "green",
                    "confidence": 0.94,
                    "validated": True,
                    "localized": True,
                    "motion_target_ready": True,
                    "source": "depth_tf",
                    "distance_m": 1.0,
                    "bearing_deg": 2.0,
                    "approach_goal": {"x_m": 0.6, "y_m": 0.0, "yaw_deg": 0.0},
                },
                {
                    "object_id": "button_red_1",
                    "object_class": "button",
                    "color": "red",
                    "confidence": 0.96,
                    "validated": True,
                    "localized": True,
                    "motion_target_ready": True,
                    "source": "depth_tf",
                    "distance_m": 0.8,
                    "bearing_deg": -3.0,
                    "approach_goal": {"x_m": 0.4, "y_m": 0.0, "yaw_deg": 0.0},
                },
            ],
        }
    )
    return client


def _execution(payload: dict[str, object]) -> dict[str, object]:
    automatic = payload["auto_execution"]
    assert isinstance(automatic, dict)
    assert automatic["enabled"] is True
    assert automatic["eligible"] is True
    assert automatic["dispatched"] is True
    execution = automatic["execution"]
    assert isinstance(execution, dict)
    command_payload = execution["execution"]
    assert isinstance(command_payload, dict)
    return command_payload


@pytest.mark.parametrize(
    ("text", "expected_action", "expected_object_id"),
    [
        ("robot, empuja la pelota naranja", "push_object", "ball_orange_1"),
        ("robot, coge la botella verde", "grasp_object", "bottle_green_1"),
        ("robot, pulsa el boton rojo", "press_button", "button_red_1"),
        ("robot, saca una foto", "take_snapshot", None),
        ("robot, acercate a la pelota naranja", "find_visual_target", "ball_orange_1"),
        ("robot, busca la pelota naranja", "find_visual_target", "ball_orange_1"),
        ("robot, explora el laboratorio", "explore_environment", None),
    ],
)
def test_permitted_simulation_actions_autoexecute_without_manual_confirmation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    expected_action: str,
    expected_object_id: str | None,
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    client = _client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": text, "session_id": f"auto-{expected_action}-{text[:8]}"},
    )

    assert response.status_code == 200
    payload = response.json()
    execution = _execution(payload)
    assert execution["command"]["action"] == expected_action
    assert execution["outcome"]["executed"] is True
    assert payload["manual_confirmation_required"] is False
    assert payload["candidate_command_text"] is None
    if expected_object_id is not None:
        assert execution["command"]["parameters"]["object_id"] == expected_object_id


@pytest.mark.parametrize(
    ("first_text", "first_action"),
    [
        ("robot, acercate a la pelota naranja", "find_visual_target"),
        ("robot, empuja la pelota naranja", "push_object"),
        ("robot, coge la botella verde", "grasp_object"),
        ("robot, pulsa el boton rojo", "press_button"),
        ("robot, explora el laboratorio", "explore_environment"),
    ],
)
@pytest.mark.parametrize("terminal_phase", ["completed", "failed", "canceled"])
def test_terminal_runtime_state_releases_next_simulation_action(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    terminal_phase: str,
    first_text: str,
    first_action: str,
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    client = _client(tmp_path)
    session_id = f"chain-{first_action}-{terminal_phase}"

    first = client.post(
        "/api/dialogue-turn",
        json={"text": first_text, "session_id": session_id},
    )
    first_execution = _execution(first.json())
    first_command = first_execution["command"]
    assert first_command["action"] == first_action
    client.app.state.runtime_action_store.update(
        {
            "available": True,
            "action_id": f"action-{terminal_phase}",
            "action": first_command["action"],
            "phase": "navigating",
            "message": "Accion en curso en simulacion.",
        }
    )

    while_busy = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, saca una foto", "session_id": session_id},
    )
    assert while_busy.status_code == 200
    assert while_busy.json()["auto_execution"]["eligible"] is False
    assert while_busy.json()["auto_execution"]["dispatched"] is False

    client.app.state.runtime_action_store.update(
        {
            "available": True,
            "action_id": f"action-{terminal_phase}",
            "action": first_command["action"],
            "phase": terminal_phase,
            "message": f"Accion {terminal_phase} en simulacion.",
        }
    )

    second = client.post(
        "/api/dialogue-turn",
        json={"text": "robot, saca una foto", "session_id": session_id},
    )

    assert second.status_code == 200
    second_execution = _execution(second.json())
    assert second_execution["command"]["action"] == "take_snapshot"
    assert second_execution["outcome"]["executed"] is True


@pytest.mark.parametrize(
    ("text", "expected_action"),
    [
        ("robot para", "stop"),
        ("para por seguridad", "stop"),
        ("robot, aborta a zona segura", "emergency_abort_to_safe_zone"),
        ("emergencia", "emergency_abort_to_safe_zone"),
    ],
)
def test_stop_and_emergency_dispatch_immediately_while_simulation_is_busy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    expected_action: str,
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    client = _client(tmp_path)
    client.app.state.runtime_action_store.update(
        {
            "action_id": "busy-before-priority",
            "phase": "navigating",
            "action": "push_object",
        }
    )

    response = client.post(
        "/api/dialogue-turn",
        json={"text": text, "session_id": f"priority-{expected_action}-{text}"},
    )

    assert response.status_code == 200
    payload = response.json()
    execution = _execution(payload)
    assert execution["command"]["action"] == expected_action
    assert execution["outcome"]["executed"] is True
    assert payload["manual_confirmation_required"] is False
    assert (
        payload["semantic_interpreter"]["execution_boundary"]["authority"]
        == "closed_priority_command_skipped_semantics"
    )
    if expected_action == "stop":
        assert payload["runtime_cancel"]["dispatched"] is True
        assert payload["runtime_cancel"]["completion_requires_action_state"] is True


def test_one_word_emergency_uses_closed_priority_path_and_waits_for_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    client = _client(tmp_path)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "emergencia", "session_id": "one-word-emergency"},
    )

    assert response.status_code == 200
    payload = response.json()
    execution = _execution(payload)
    assert execution["command"]["action"] == "emergency_abort_to_safe_zone"
    assert payload["auto_execution"]["completion_requires_action_state"] is True
    assert (
        payload["semantic_interpreter"]["execution_boundary"]["authority"]
        == "closed_priority_command_skipped_semantics"
    )


def test_unknown_phrase_clarifies_and_never_dispatches_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    client = _client(tmp_path)
    task_calls: list[str] = []
    original_handle_command = client.app.state.task_manager.handle_command

    def observe(command: object, **kwargs: object) -> object:
        task_calls.append(str(getattr(getattr(command, "action", None), "value", "")))
        return original_handle_command(command, **kwargs)

    monkeypatch.setattr(client.app.state.task_manager, "handle_command", observe)
    client.app.state.runtime_action_store.update(
        {
            "action_id": "busy-before-unknown",
            "phase": "navigating",
            "action": "push_object",
        }
    )

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "ponme un cafe", "session_id": "unknown-is-not-stop"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_node"] == "unknown_intent"
    assert payload["blocked"] is False
    assert payload["candidate_command_text"] is None
    assert payload["auto_execution"]["dispatched"] is False
    assert task_calls == []


def test_hardware_never_inherits_simulation_dialogue_auto_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "0")
    client = _client(tmp_path)
    task_calls: list[str] = []
    original_handle_command = client.app.state.task_manager.handle_command

    def observe(command: object, **kwargs: object) -> object:
        task_calls.append(str(getattr(getattr(command, "action", None), "value", "")))
        return original_handle_command(command, **kwargs)

    monkeypatch.setattr(client.app.state.task_manager, "handle_command", observe)

    for text, session_id in (
        ("robot, aborta a zona segura", "hardware-emergency-no-auto"),
        ("robot, explora el laboratorio", "hardware-scan-no-auto"),
    ):
        response = client.post(
            "/api/dialogue-turn",
            json={"text": text, "session_id": session_id},
        )

        assert response.status_code == 200
        automatic = response.json()["auto_execution"]
        assert automatic["enabled"] is False
        assert automatic["eligible"] is False
        assert automatic["dispatched"] is False
    assert task_calls == []


def test_real_object_ambiguity_is_the_only_dialogue_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    client = _client(tmp_path)
    client.app.state.perception_inventory_store.update(
        {
            "scenario": "lab_discovery",
            "mode": "semantic_discovery_ground_truth",
            "source": "semantic_discovery_ground_truth",
            "detections": [
                {
                    "object_id": "ball_orange_1",
                    "label": "Pelota naranja izquierda",
                    "object_class": "ball",
                    "color": "orange",
                    "distance_m": 1.2,
                    "bearing_deg": 35.0,
                    "confidence": 0.94,
                    "approach_goal": {"x_m": 0.8, "y_m": 0.4, "yaw_deg": 20.0},
                },
                {
                    "object_id": "ball_orange_2",
                    "label": "Pelota naranja derecha",
                    "object_class": "ball",
                    "color": "orange",
                    "distance_m": 1.5,
                    "bearing_deg": -42.0,
                    "confidence": 0.91,
                    "approach_goal": {"x_m": 1.0, "y_m": -0.5, "yaw_deg": -25.0},
                },
            ],
        }
    )

    response = client.post(
        "/api/dialogue-turn",
        json={
            "text": "robot, acercate a la pelota naranja",
            "session_id": "real-ambiguity",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["graph_node"] == "clarifying_object"
    assert len(payload["ambiguity_candidates"]) == 2
    assert payload["auto_execution"]["eligible"] is False
    assert payload["auto_execution"]["dispatched"] is False


def test_hardware_keeps_d1_simulation_only_even_with_legacy_flags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_ARM_LAB")
    parser = RuleIntentParser()
    command = parser.parse("robot, pulsa el boton rojo")

    missing_arm = SafetySupervisor(
        target_mode="HARDWARE_ARM_LAB",
        real_arm_enabled=True,
        hardware_arm_capability_enabled=False,
    ).evaluate(command)
    assert missing_arm.allowed is False
    assert missing_arm.requires_confirmation is False

    enabled_arm = SafetySupervisor(
        target_mode="HARDWARE_ARM_LAB",
        real_arm_enabled=True,
        hardware_arm_capability_enabled=True,
    ).evaluate(command)
    assert enabled_arm.allowed is False
    assert enabled_arm.requires_confirmation is False
    assert "exclusivamente en simulacion" in str(enabled_arm.reason)

    command.parameters.update(
        {
            "target_name": "button_red_1",
            "object_id": "button_red_1",
            "object_class": "button",
            "color": "red",
            "perception_validated": True,
        }
    )
    technical_id_is_not_a_hardware_bypass = SafetySupervisor(
        target_mode="HARDWARE_ARM_LAB",
        real_arm_enabled=True,
        hardware_arm_capability_enabled=True,
    ).evaluate(command)
    assert technical_id_is_not_a_hardware_bypass.allowed is False
    assert technical_id_is_not_a_hardware_bypass.requires_confirmation is False
