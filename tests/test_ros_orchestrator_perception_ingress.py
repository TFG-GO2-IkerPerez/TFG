from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from intent_parser import RuleIntentParser
from task_manager.ros_orchestrator import (
    VoiceOrchestratorNode,
    resolve_authoritative_target,
)


NOW = datetime(2026, 7, 13, 12, 0, tzinfo=timezone.utc)


def _inventory(
    *,
    updated_at: datetime = NOW,
    ambiguous: bool = False,
    validated: bool = True,
    source: str = "semantic_discovery_ground_truth",
) -> dict[str, object]:
    return {
        "schema": "tfg.perception.inventory.v1",
        "available": True,
        "updated_at": updated_at.isoformat(),
        "scenario": "lab_discovery",
        "source": source,
        "detections": [
            {
                "object_id": "ball_blue_1",
                "object_class": "ball",
                "color": "blue",
                "confidence": 0.91,
                "ambiguous": ambiguous,
                "localized": True,
                "validated": validated,
                "motion_target_ready": validated,
                "source": source,
                "affordances": [
                    "approach",
                    "take_snapshot",
                    "inspect_object",
                    "push_object",
                ],
                "approach_goal": {"x_m": 1.25, "y_m": -0.4, "yaw_deg": 12.0},
            }
        ],
    }


def _resolve(
    inventory: dict[str, object] | None,
    *,
    object_id: str = "ball_blue_1",
    target_mode: str = "SIMULATION",
):
    command = RuleIntentParser().parse("robot, busca la pelota azul", source="test")
    return resolve_authoritative_target(
        command,
        {
            "object_id": object_id,
            "perception_validated": True,
            "perception_source": "client_spoof",
        },
        inventory,
        received_age_s=0.1,
        max_age_s=300.0,
        target_mode=target_mode,
        now=NOW,
    )


def test_fresh_unique_target_uses_only_authoritative_inventory_values() -> None:
    resolution = _resolve(_inventory())

    assert resolution.allowed is True
    assert resolution.parameters == {
        "object_id": "ball_blue_1",
        "target_name": "ball_blue_1",
        "object_class": "ball",
        "color": "blue",
        "perception_source": "semantic_discovery_ground_truth",
        "perception_confidence": 0.91,
        "perception_validated": True,
        "x_m": 1.25,
        "y_m": -0.4,
        "yaw_deg": 12.0,
    }


def test_client_validation_and_unknown_object_id_cannot_authorize_motion() -> None:
    resolution = _resolve(_inventory(), object_id="client_invented_object")

    assert resolution.allowed is False
    assert "object_id" in str(resolution.reason)
    assert "barrido" in str(resolution.reason)


@pytest.mark.parametrize(
    ("inventory", "reason_fragment"),
    [
        (_inventory(updated_at=NOW - timedelta(seconds=301)), "caducado"),
        (_inventory(ambiguous=True), "ambigua"),
        (_inventory(validated=False), "localizacion espacial validada"),
        (_inventory(source="client_claimed_depth"), "localizacion espacial validada"),
    ],
)
def test_stale_ambiguous_or_unvalidated_inventory_fails_closed(
    inventory: dict[str, object], reason_fragment: str
) -> None:
    resolution = _resolve(inventory)

    assert resolution.allowed is False
    assert reason_fragment in str(resolution.reason)


def test_object_level_staleness_cannot_be_hidden_by_fresh_inventory() -> None:
    inventory = _inventory()
    selected = inventory["detections"][0]
    selected.update(
        {
            "stale": True,
            "observed_in_current_frame": False,
            "last_seen_age_s": 0.2,
        }
    )

    resolution = _resolve(inventory)

    assert resolution.allowed is False
    assert "objeto" in str(resolution.reason)
    assert "frescura" in str(resolution.reason)


def test_hardware_requires_explicit_scan_review_context() -> None:
    inventory = _inventory(source="depth_tf")

    without_review = _resolve(inventory, target_mode="HARDWARE_FULL_LAB")
    assert without_review.allowed is False
    assert "barrido completo y aceptado" in str(without_review.reason)

    inventory.update(
        {
            "scan_coverage_complete": True,
            "operator_accepted": True,
            "must_rescan": False,
        }
    )
    with_review = _resolve(inventory, target_mode="HARDWARE_FULL_LAB")
    assert with_review.allowed is True


def test_stop_status_and_emergency_do_not_depend_on_perception_inventory() -> None:
    parser = RuleIntentParser()

    for text in ("robot para", "robot estado", "aborta emergencia a zona segura"):
        resolution = resolve_authoritative_target(
            parser.parse(text, source="test"),
            {},
            None,
            received_age_s=None,
            max_age_s=5.0,
            target_mode="HARDWARE_FULL_LAB",
            now=NOW,
        )
        assert resolution.allowed is True
        assert resolution.parameters == {}


def test_parameter_overrides_are_selection_hints_not_validation_evidence() -> None:
    node = VoiceOrchestratorNode.__new__(VoiceOrchestratorNode)

    filtered = node._safe_parameter_overrides(
        json.dumps(
            {
                "object_id": "ball_blue_1",
                "object_class": "ball",
                "color": "blue",
                "target_name": "spoofed_target",
                "perception_validated": True,
                "perception_source": "spoofed_source",
                "perception_confidence": 1.0,
            }
        )
    )

    assert filtered == {
        "object_id": "ball_blue_1",
        "object_class": "ball",
        "color": "blue",
    }


def test_rejected_service_request_never_reaches_task_manager_or_command_topic() -> None:
    class RejectOnlyManager:
        state = "idle"
        last_outcome = None

        def handle_command(self, *args, **kwargs):
            raise AssertionError("blocked object motion reached TaskManager")

        def snapshot(self) -> dict[str, object]:
            return {"state": self.state}

    class RecordingPublisher:
        def __init__(self) -> None:
            self.messages: list[object] = []

        def publish(self, message: object) -> None:
            self.messages.append(message)

    node = VoiceOrchestratorNode.__new__(VoiceOrchestratorNode)
    node.parser = RuleIntentParser()
    node.task_manager = RejectOnlyManager()
    node.target_mode = "SIMULATION"
    node.perception_inventory_max_age_s = 300.0
    node._perception_lock = threading.RLock()
    node._perception_inventory = None
    node._perception_received_monotonic = None
    node._scan_review = {
        "scan_coverage_complete": False,
        "operator_accepted": False,
        "must_rescan": True,
        "inventory_updated_at": None,
    }
    node.command_publisher = RecordingPublisher()
    node.result_publisher = RecordingPublisher()
    node.status_publisher = RecordingPublisher()
    node._outcome_to_msg = lambda outcome: outcome
    request = SimpleNamespace(
        source="test",
        text="robot, busca la pelota azul",
        parameter_overrides_json=json.dumps(
            {"object_id": "invented", "perception_validated": True}
        ),
        auto_confirm=True,
        confirmation_count=1,
        command_id="blocked-command",
    )
    response = SimpleNamespace()

    returned = node._handle_submit_high_level_command(request, response)

    assert returned is response
    assert response.accepted is False
    assert response.executed is False
    assert "inventario perceptivo local" in response.message
    assert node.command_publisher.messages == []
    assert len(node.result_publisher.messages) == 1
    assert len(node.status_publisher.messages) == 1


def test_hardware_scan_review_is_bound_to_exact_inventory_version() -> None:
    node = VoiceOrchestratorNode.__new__(VoiceOrchestratorNode)
    node.target_mode = "HARDWARE_MICRO_LAB"
    node.perception_inventory_max_age_s = 5.0
    node._perception_lock = threading.RLock()
    inventory = _inventory(
        updated_at=datetime.now(timezone.utc),
        source="depth_tf",
    )
    updated_at = str(inventory["updated_at"])
    node._perception_inventory = inventory
    node._perception_received_monotonic = time.monotonic()
    node._scan_review = {
        "scan_coverage_complete": True,
        "operator_accepted": True,
        "must_rescan": False,
        "inventory_updated_at": updated_at,
    }
    command = RuleIntentParser().parse("robot, busca la pelota azul", source="test")

    accepted = node._resolve_command_target(command, {"object_id": "ball_blue_1"})
    assert accepted.allowed is True

    node._perception_inventory = {
        **inventory,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    rejected = node._resolve_command_target(command, {"object_id": "ball_blue_1"})
    assert rejected.allowed is False
    assert "barrido completo y aceptado" in str(rejected.reason)
