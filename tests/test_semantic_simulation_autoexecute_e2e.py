"""ASGI coverage for non-actuating semantic recovery and simulation dispatch."""

from __future__ import annotations

import json
import urllib.error
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")

from intent_parser import RuleIntentParser  # noqa: E402
from tests.asgi_client import ASGISyncClient  # noqa: E402
from voice_gateway.app import create_app  # noqa: E402
from voice_gateway.config import get_settings  # noqa: E402


NATURAL_RETURN_HOME_TEXT = "retorna al punto de partida"


class _JsonResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def __enter__(self) -> "_JsonResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


def _settings(
    tmp_path: Path,
    *,
    backend: str = "local_model",
    auto_execute: bool = False,
    local_endpoint: str = "http://127.0.0.1:8080/v1/chat/completions",
    gemini_key: str = "",
    local_first_before_cloud: bool = True,
) -> object:
    return replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        semantic_interpreter_backend=backend,
        semantic_interpreter_timeout_seconds=1.0,
        semantic_interpreter_gemini_api_key=gemini_key,
        semantic_interpreter_gemini_model="gemini-test",
        semantic_interpreter_gemini_endpoint=(
            "https://generativelanguage.googleapis.com/v1beta/interactions"
        ),
        semantic_interpreter_local_endpoint=local_endpoint,
        semantic_interpreter_local_model="semantic-local-test",
        semantic_interpreter_local_format="openai_chat",
        semantic_interpreter_local_first_before_cloud=local_first_before_cloud,
        semantic_interpreter_attach_dialogue=True,
        semantic_interpreter_recover_unknown_text=True,
        semantic_interpreter_recovery_min_confidence=0.80,
        simulation_auto_execute_dialogue=auto_execute,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=5,
    )


def _orange_ball_inventory() -> dict[str, object]:
    return {
        "scenario": "lab_discovery",
        "mode": "localized_3d",
        "source": "semantic_simulation_e2e",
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
            }
        ],
    }


def _duplicate_blue_ball_inventory() -> dict[str, object]:
    inventory = _orange_ball_inventory()
    inventory["detections"] = [
        {
            "object_id": "ball_blue_1",
            "object_class": "ball",
            "color": "blue",
            "confidence": 0.95,
            "validated": True,
            "localized": True,
            "motion_target_ready": True,
            "source": "depth_tf",
            "distance_m": 1.0,
            "bearing_deg": -15.0,
            "approach_goal": {"x_m": 0.7, "y_m": -0.2, "yaw_deg": -10.0},
        },
        {
            "object_id": "ball_blue_2",
            "object_class": "ball",
            "color": "blue",
            "confidence": 0.95,
            "validated": True,
            "localized": True,
            "motion_target_ready": True,
            "source": "depth_tf",
            "distance_m": 1.3,
            "bearing_deg": 18.0,
            "approach_goal": {"x_m": 0.9, "y_m": 0.3, "yaw_deg": 15.0},
        },
    ]
    return inventory


def _green_bottle_inventory() -> dict[str, object]:
    inventory = _orange_ball_inventory()
    inventory["detections"] = [
        {
            "object_id": "bottle_green_1",
            "object_class": "bottle",
            "color": "green",
            "confidence": 0.96,
            "validated": True,
            "localized": True,
            "motion_target_ready": True,
            "source": "depth_tf",
            "distance_m": 1.4,
            "bearing_deg": -6.0,
            "approach_goal": {"x_m": 1.0, "y_m": -0.1, "yaw_deg": -4.0},
        }
    ]
    return inventory


def _proposed_return_home_candidate() -> dict[str, object]:
    return {
        "intent": "return_home",
        "requested_action": "return_home",
        "object": None,
        "ambiguity": "none",
        "candidate_status": "proposed",
        "confidence": 0.95,
    }


def _proposed_ball_approach_candidate() -> dict[str, object]:
    return {
        "intent": "approach_object",
        "requested_action": "approach",
        "object": {
            "object_id": "ball_orange_1",
            "class": "ball",
            "color": "orange",
            "reference": "nearest",
        },
        "ambiguity": "none",
        "candidate_status": "proposed",
        "confidence": 0.95,
    }


def _observe_execution_boundaries(
    client: ASGISyncClient, monkeypatch: pytest.MonkeyPatch
) -> tuple[list[str], list[str], list[str]]:
    dialogue_safety_calls: list[str] = []
    task_safety_calls: list[str] = []
    task_calls: list[str] = []

    dialogue_safety = client.app.state.safety_supervisor
    original_dialogue_evaluate = dialogue_safety.evaluate

    def observe_dialogue_safety(command: object) -> object:
        dialogue_safety_calls.append(str(getattr(command, "action", "")))
        return original_dialogue_evaluate(command)

    monkeypatch.setattr(dialogue_safety, "evaluate", observe_dialogue_safety)

    task_manager = client.app.state.task_manager
    task_safety = task_manager.safety_supervisor
    original_task_evaluate = task_safety.evaluate
    original_handle_command = task_manager.handle_command

    def observe_task_safety(command: object) -> object:
        task_safety_calls.append(str(getattr(command, "action", "")))
        return original_task_evaluate(command)

    def observe_task(command: object, **kwargs: object) -> object:
        task_calls.append(str(getattr(command, "action", "")))
        return original_handle_command(command, **kwargs)

    monkeypatch.setattr(task_safety, "evaluate", observe_task_safety)
    monkeypatch.setattr(task_manager, "handle_command", observe_task)
    return dialogue_safety_calls, task_safety_calls, task_calls


def test_rules_first_semantic_recovery_revalidates_then_autoexecutes_via_dialogue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    requests: list[str] = []

    def fake_urlopen(request: Any, timeout: float) -> _JsonResponse:
        assert timeout == 1.0
        requests.append(request.full_url)
        return _JsonResponse(
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(_proposed_return_home_candidate())
                        }
                    }
                ]
            }
        )

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen", fake_urlopen
    )
    client = ASGISyncClient(create_app(_settings(tmp_path, auto_execute=True)))
    dialogue_safety_calls, task_safety_calls, task_calls = (
        _observe_execution_boundaries(client, monkeypatch)
    )

    assert RuleIntentParser().parse(NATURAL_RETURN_HOME_TEXT).action.value == "unknown"

    response = client.post(
        "/api/dialogue-turn",
        json={"text": NATURAL_RETURN_HOME_TEXT, "session_id": "local-auto-simulation"},
    )

    assert response.status_code == 200
    payload = response.json()
    semantic = payload["semantic_interpreter"]
    candidate = semantic["candidate"]
    recovery = semantic["recovery"]
    automatic = payload["auto_execution"]
    assert requests == []
    assert semantic["provider"]["active_backend"] == "rules"
    assert semantic["provider"]["local_model"]["attempted"] is False
    assert candidate["candidate_status"] == "proposed"
    assert candidate["requested_action"] == "return_home"
    assert candidate["safety"]["may_publish_ros"] is False
    assert candidate["safety"]["may_call_task_manager"] is False
    assert semantic["execution_boundary"]["executed"] is False
    assert recovery["applied"] is True
    assert recovery["canonical_text"] == candidate["reparse_hint"]["canonical_text"]
    assert recovery["canonical_text"] == "robot, vuelve al origen"
    assert payload["semantic_frame"]["router"] == "closed_graph_orchestrator"
    assert payload["command"]["action"] == "return_home"
    assert payload["safety"]["allowed"] is True
    assert dialogue_safety_calls
    assert task_safety_calls == ["CommandAction.RETURN_HOME"]
    assert task_calls == ["CommandAction.RETURN_HOME"]
    assert automatic["enabled"] is True
    assert automatic["eligible"] is True
    assert automatic["dispatched"] is True
    assert automatic["execution"]["dialogue_handoff"]["candidate_consumed"] is True
    assert automatic["execution"]["execution"]["outcome"]["executed"] is True


def test_rules_first_action_paraphrase_escapes_generic_menu_and_autoexecutes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    requests: list[str] = []

    def fake_urlopen(request: Any, timeout: float) -> _JsonResponse:
        assert timeout == 1.0
        requests.append(request.full_url)
        return _JsonResponse(
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(_proposed_ball_approach_candidate())
                        }
                    }
                ]
            }
        )

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen", fake_urlopen
    )
    client = ASGISyncClient(create_app(_settings(tmp_path, auto_execute=True)))
    client.app.state.perception_inventory_store.update(_orange_ball_inventory())
    _, task_safety_calls, task_calls = _observe_execution_boundaries(
        client, monkeypatch
    )

    response = client.post(
        "/api/dialogue-turn",
        json={
            "text": "acorta la distancia con el balon naranja",
            "session_id": "local-object-paraphrase",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    semantic = payload["semantic_interpreter"]
    assert requests == []
    assert semantic["provider"]["active_backend"] == "rules"
    assert semantic["provider"]["local_model"]["attempted"] is False
    assert semantic["recovery"]["applied"] is True
    assert semantic["recovery"]["canonical_text"] == (
        "robot, acercate a la pelota naranja"
    )
    assert payload["graph_node"] != "object_affordance_menu"
    assert payload["command"]["action"] == "find_visual_target"
    assert payload["auto_execution"]["dispatched"] is True
    assert task_safety_calls == ["CommandAction.FIND_VISUAL_TARGET"]
    assert task_calls == ["CommandAction.FIND_VISUAL_TARGET"]


@pytest.mark.parametrize(
    (
        "text",
        "inventory_factory",
        "expected_canonical",
        "expected_action",
    ),
    [
        (
            "aparta con un empuje suave el balon naranja",
            _orange_ball_inventory,
            "robot, empuja la pelota naranja",
            "CommandAction.PUSH_OBJECT",
        ),
        (
            "inmortaliza el recipiente esmeralda",
            _green_bottle_inventory,
            "robot, saca una foto de la botella verde",
            "CommandAction.TAKE_SNAPSHOT",
        ),
    ],
    ids=["natural-push", "natural-front-snapshot"],
)
def test_rules_first_object_paraphrases_reenter_closed_graph_before_dispatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    inventory_factory: Any,
    expected_canonical: str,
    expected_action: str,
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    client = ASGISyncClient(create_app(_settings(tmp_path, auto_execute=True)))
    client.app.state.perception_inventory_store.update(inventory_factory())
    _, task_safety_calls, task_calls = _observe_execution_boundaries(
        client, monkeypatch
    )

    response = client.post(
        "/api/dialogue-turn",
        json={"text": text, "session_id": f"local-{expected_action.lower()}"},
    )

    assert response.status_code == 200
    payload = response.json()
    semantic = payload["semantic_interpreter"]
    assert semantic["provider"]["active_backend"] == "rules"
    assert semantic["provider"]["local_model"]["attempted"] is False
    assert semantic["recovery"]["applied"] is True
    assert semantic["recovery"]["canonical_text"] == expected_canonical
    assert payload["auto_execution"]["dispatched"] is True
    if expected_action == "CommandAction.TAKE_SNAPSHOT":
        executed_command = payload["auto_execution"]["execution"]["execution"][
            "command"
        ]
        assert executed_command["parameters"]["camera"] == "front"
        assert executed_command["parameters"]["object_class"] == "bottle"
        assert executed_command["parameters"]["color"] == "green"
    assert task_safety_calls == [expected_action]
    assert task_calls == [expected_action]


def test_recovered_candidate_never_autoexecutes_in_hardware_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "0")

    def fake_urlopen(_request: Any, timeout: float) -> _JsonResponse:
        assert timeout == 1.0
        return _JsonResponse(
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(_proposed_return_home_candidate())
                        }
                    }
                ]
            }
        )

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen", fake_urlopen
    )
    client = ASGISyncClient(create_app(_settings(tmp_path, auto_execute=True)))
    _, _, task_calls = _observe_execution_boundaries(client, monkeypatch)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": NATURAL_RETURN_HOME_TEXT, "session_id": "local-hardware"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["semantic_interpreter"]["recovery"]["applied"] is True
    assert payload["semantic_interpreter"]["execution_boundary"]["executed"] is False
    assert payload["candidate_command_text"] == "robot, vuelve al origen"
    assert payload["auto_execution"] == {
        "enabled": False,
        "eligible": False,
        "dispatched": False,
        "mode": "HARDWARE",
        "policy": "simulation_safe_actions_only",
        "hardware_confirmation_unchanged": True,
    }
    assert task_calls == []


def test_inventory_semantics_recovers_false_object_miss_as_read_only_dialogue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    client = ASGISyncClient(
        create_app(
            _settings(
                tmp_path,
                backend="rules",
                auto_execute=True,
                local_endpoint="",
            )
        )
    )
    client.app.state.perception_inventory_store.update(_orange_ball_inventory())
    _, _, task_calls = _observe_execution_boundaries(client, monkeypatch)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": "mira que objetos hay", "session_id": "inventory-recovery"},
    )

    assert response.status_code == 200
    payload = response.json()
    semantic = payload["semantic_interpreter"]
    assert semantic["candidate"]["intent"] == "report_inventory"
    assert semantic["candidate"]["reparse_hint"]["canonical_text"] == (
        "dime el inventario"
    )
    assert semantic["recovery"] == {
        "applied": True,
        "method": "semantic_interpreter",
        "canonical_text": "dime el inventario",
        "reason": "read_only_inventory_reparsed_by_dialogue_graph",
        "confidence": 0.92,
        "min_confidence": 0.8,
        "candidate_source": "deterministic_rules",
        "active_backend": "rules",
    }
    assert payload["graph_node"] == "goal_selection"
    assert payload["candidate_action"] == "perception_inventory_report"
    assert payload["blocked"] is False
    assert payload["command"] is None
    assert "pelota naranja" in payload["spoken_response"].lower()
    assert payload["auto_execution"]["eligible"] is False
    assert payload["auto_execution"]["dispatched"] is False
    assert task_calls == []


@pytest.mark.parametrize(
    ("text", "inventory", "assertion"),
    [
        (
            "ponme un cafe",
            None,
            lambda payload: payload["semantic_interpreter"]["candidate"][
                "candidate_status"
            ]
            == "needs_clarification",
        ),
        (
            "robot, acercate a la pelota azul",
            _duplicate_blue_ball_inventory(),
            lambda payload: payload["graph_node"] == "clarifying_object",
        ),
    ],
    ids=["needs-clarification", "ambiguous-object"],
)
def test_clarification_or_ambiguity_never_dispatches_automatic_execution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    inventory: dict[str, object] | None,
    assertion: Any,
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "SIMULATION")
    client = ASGISyncClient(
        create_app(
            _settings(
                tmp_path,
                backend="rules",
                auto_execute=True,
                local_endpoint="",
            )
        )
    )
    if inventory is not None:
        client.app.state.perception_inventory_store.update(inventory)
    _, _, task_calls = _observe_execution_boundaries(client, monkeypatch)

    response = client.post(
        "/api/dialogue-turn",
        json={"text": text, "session_id": f"no-auto-{text[:8]}"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert assertion(payload)
    assert payload["semantic_interpreter"]["recovery"]["applied"] is False
    assert payload["auto_execution"]["enabled"] is True
    assert payload["auto_execution"]["eligible"] is False
    assert payload["auto_execution"]["dispatched"] is False
    assert task_calls == []


def test_local_failure_then_gemini_failure_falls_back_to_rules_without_dispatching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests: list[str] = []

    def failing_urlopen(request: Any, timeout: float) -> object:
        assert timeout > 0
        requests.append(request.full_url)
        raise urllib.error.URLError("simulated model outage")

    monkeypatch.setattr(
        "voice_gateway.semantic_interpreter.urllib.request.urlopen", failing_urlopen
    )
    client = ASGISyncClient(
        create_app(
            _settings(
                tmp_path,
                backend="cloud_gemini",
                local_endpoint="http://127.0.0.1:8080/v1/chat/completions",
                gemini_key="test-key",
                local_first_before_cloud=True,
            )
        )
    )
    _, _, task_calls = _observe_execution_boundaries(client, monkeypatch)

    response = client.post("/api/semantic-interpret", json={"text": "ponme un cafe"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"]["active_backend"] == "rules_fallback"
    assert payload["provider"]["local_model"]["attempted"] is True
    assert payload["provider"]["cloud"]["attempted"] is True
    assert payload["candidate"]["source"] == "deterministic_rules"
    assert payload["candidate"]["candidate_status"] == "needs_clarification"
    assert payload["candidate"]["safety"]["may_publish_ros"] is False
    assert payload["candidate"]["safety"]["may_call_task_manager"] is False
    assert requests[0] == "http://127.0.0.1:8080/v1/chat/completions"
    assert any("generativelanguage.googleapis.com" in url for url in requests[1:])
    assert client.app.state.ros_client is None
    assert task_calls == []
