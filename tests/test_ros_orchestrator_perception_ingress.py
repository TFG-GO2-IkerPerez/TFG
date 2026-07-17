from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from intent_parser import RuleIntentParser
from go2_bridge.authority import (
    AuthorityKey,
    LiveSafetyAuthoritySigner,
    LiveSafetyAuthorityVerifier,
    TelemetryAuthoritySigner,
    TelemetryAuthorityVerifier,
)
from task_manager.live_motion_safety import LiveMotionSafetyState
from task_manager.ros_orchestrator import (
    VoiceOrchestratorNode,
    perception_inventory_qos,
    resolve_authoritative_target,
    validate_telemetry_status_payload,
)


NOW = datetime(2026, 7, 13, 12, 0, tzinfo=timezone.utc)
TELEMETRY_SOURCE_TOPICS = {
    "low_state": ("/lowstate", "unitree_go/msg/LowState"),
    "sport_mode": ("/sportmodestate", "unitree_go/msg/SportModeState"),
    "odometry": ("/utlidar/robot_odom", "nav_msgs/msg/Odometry"),
    "point_cloud": ("/utlidar/cloud", "sensor_msgs/msg/PointCloud2"),
}
EXPECTED_TELEMETRY_SOURCES = {
    name: {"topic": topic, "message_type": message_type}
    for name, (topic, message_type) in TELEMETRY_SOURCE_TOPICS.items()
}


def _telemetry_verifier(
    keys: AuthorityKey | tuple[AuthorityKey, ...],
    *,
    now_ns: int = 100_100_000_000,
) -> TelemetryAuthorityVerifier:
    now = datetime.fromtimestamp(now_ns / 1_000_000_000, tz=timezone.utc)
    return TelemetryAuthorityVerifier(keys, utc_clock=lambda: now, max_age_s=60.0)


def _signed_telemetry_status(
    key: AuthorityKey,
    *,
    sequence: int = 7,
    generated_at_ns: int = 100_000_000_000,
    source_max_age_s: float = 1.0,
) -> dict[str, object]:
    outputs = {
        "health": "/tfg/go2/health",
        "motion_mode": "/tfg/go2/motion_mode",
        "odometry": "/tfg/go2/odom",
        "point_cloud": "/tfg/go2/cloud",
        "telemetry_status": "/tfg/go2/telemetry_status",
    }
    sources = {
        name: {
            "topic": topic,
            "message_type": message_type,
            "supported": True,
            "seen": True,
            "valid": True,
            "ready": True,
            "receive": {
                "age_s": 0.05,
                "max_age_s": source_max_age_s,
                "freshness": "fresh",
            },
            "source": {
                "age_s": 0.05,
                "max_age_s": source_max_age_s,
                "freshness": "fresh",
            },
        }
        for name, (topic, message_type) in TELEMETRY_SOURCE_TOPICS.items()
    }
    source_manifest = {
        name: {
            "topic": source["topic"],
            "message_type": source["message_type"],
            "ready": True,
            "receive_freshness": "fresh",
            "source_freshness": "fresh",
        }
        for name, source in sources.items()
    }
    payload = {
        "schema": "tfg.go2.telemetry-status.v1",
        "generated_at_ns": generated_at_ns,
        "clock": "ros_clock",
        "read_only": True,
        "control_capable": False,
        "decision_authority": "observation_and_motion_safety_only",
        "authority_ready": True,
        "motion_safety_inputs_ready": True,
        "safety_snapshot": {
            "health": {
                "battery_soc": 0.9,
                "motor_temp_c": 38.0,
                "fault": False,
            },
            "motion_mode": {"mode": "ai", "fault": False},
        },
        "source_manifest": source_manifest,
        "sources": sources,
        "outputs": outputs,
    }
    return TelemetryAuthoritySigner(
        key, nonce_factory=lambda: f"telemetry-nonce-{sequence}"
    ).sign(payload, sequence=sequence)


def test_telemetry_status_requires_hmac_freshness_closed_sources_and_anti_replay() -> (
    None
):
    key = AuthorityKey("telemetry", "1", b"Q" * 32)
    status = _signed_telemetry_status(key)
    identity = _telemetry_verifier(key).verify(status)
    outputs = dict(status["outputs"])

    accepted = validate_telemetry_status_payload(
        status,
        identity,
        expected_outputs=outputs,
        expected_sources=EXPECTED_TELEMETRY_SOURCES,
        now_ros_ns=100_100_000_000,
        max_age_s=1.5,
        previous_sequence=None,
    )
    assert accepted.sequence == 7
    assert accepted.battery_soc == pytest.approx(0.9)
    assert accepted.mode == "ai"
    assert accepted.remaining_ttl_s == pytest.approx(0.85)
    with pytest.raises(ValueError, match="did not advance"):
        validate_telemetry_status_payload(
            status,
            identity,
            expected_outputs=outputs,
            expected_sources=EXPECTED_TELEMETRY_SOURCES,
            now_ros_ns=100_100_000_000,
            max_age_s=1.5,
            previous_sequence=7,
        )

    stale = _signed_telemetry_status(key, sequence=8, generated_at_ns=90_000_000_000)
    stale_identity = _telemetry_verifier(key).verify(stale)
    with pytest.raises(ValueError, match="stale"):
        validate_telemetry_status_payload(
            stale,
            stale_identity,
            expected_outputs=outputs,
            expected_sources=EXPECTED_TELEMETRY_SOURCES,
            now_ros_ns=100_100_000_000,
            max_age_s=1.5,
            previous_sequence=7,
        )

    tampered = _signed_telemetry_status(key, sequence=9)
    tampered["sources"]["odometry"]["ready"] = False
    with pytest.raises(ValueError, match="signature is invalid"):
        _telemetry_verifier(key).verify(tampered)


def test_signed_telemetry_rejects_manifest_mismatch_and_preserves_arrival_age() -> None:
    key = AuthorityKey("telemetry", "1", b"R" * 32)
    status = _signed_telemetry_status(
        key,
        sequence=10,
        generated_at_ns=100_000_000_000,
        source_max_age_s=5.0,
    )
    unsigned = {name: value for name, value in status.items() if name != "authority"}
    unsigned["source_manifest"]["low_state"]["topic"] = "/wrong-lowstate"
    inconsistent = TelemetryAuthoritySigner(
        key, nonce_factory=lambda: "inconsistent-manifest"
    ).sign(unsigned, sequence=11)
    inconsistent_identity = _telemetry_verifier(key).verify(inconsistent)

    with pytest.raises(ValueError, match="not bound"):
        validate_telemetry_status_payload(
            inconsistent,
            inconsistent_identity,
            expected_outputs=dict(inconsistent["outputs"]),
            expected_sources=EXPECTED_TELEMETRY_SOURCES,
            now_ros_ns=100_100_000_000,
            max_age_s=1.5,
            previous_sequence=10,
        )

    old_on_arrival = _signed_telemetry_status(
        key,
        sequence=12,
        generated_at_ns=100_000_000_000,
        source_max_age_s=5.0,
    )
    old_identity = _telemetry_verifier(key).verify(old_on_arrival)
    accepted = validate_telemetry_status_payload(
        old_on_arrival,
        old_identity,
        expected_outputs=dict(old_on_arrival["outputs"]),
        expected_sources=EXPECTED_TELEMETRY_SOURCES,
        now_ros_ns=101_400_000_000,
        max_age_s=1.5,
        previous_sequence=11,
    )

    assert accepted.remaining_ttl_s == pytest.approx(0.1)


def test_orchestrator_accepts_per_authority_sequences_and_raw_topics_only_close() -> (
    None
):
    monotonic = {"value": 40.0}
    state = LiveMotionSafetyState(
        clock=lambda: monotonic["value"],
        require_telemetry_attestation=True,
        telemetry_attestation_max_age_s=1.5,
    )
    state.update_scan(
        [2.0],
        angle_min=0.0,
        angle_increment=1.0,
        range_min=0.1,
        range_max=8.0,
    )
    state.update_odom(x_m=0.0, y_m=0.0)
    key_a = AuthorityKey("telemetry-a", "1", b"A" * 32)
    key_b = AuthorityKey("telemetry-b", "1", b"B" * 32)
    node = VoiceOrchestratorNode.__new__(VoiceOrchestratorNode)
    node.live_motion_safety = state
    node._telemetry_authority_verifier = _telemetry_verifier((key_a, key_b))
    node._telemetry_authority_error = None
    node._telemetry_sequence_high_water = {}
    node._telemetry_lock = threading.RLock()
    node._telemetry_expected_outputs = dict(_signed_telemetry_status(key_a)["outputs"])
    node._telemetry_expected_sources = EXPECTED_TELEMETRY_SOURCES
    node.get_clock = lambda: SimpleNamespace(
        now=lambda: SimpleNamespace(nanoseconds=100_100_000_000)
    )
    warnings: list[str] = []
    node.get_logger = lambda: SimpleNamespace(warning=warnings.append)

    node._handle_telemetry_status(
        SimpleNamespace(data=json.dumps(_signed_telemetry_status(key_a, sequence=7)))
    )
    node._handle_telemetry_status(
        SimpleNamespace(data=json.dumps(_signed_telemetry_status(key_b, sequence=1)))
    )

    assert state.readiness(target_mode="HARDWARE_MICRO_LAB")["movement_allowed"]
    assert sorted(node._telemetry_sequence_high_water.values()) == [1, 7]
    assert warnings == []

    monotonic["value"] = 40.5
    node._handle_safety_health(
        SimpleNamespace(
            data=json.dumps(
                {
                    "schema": "tfg.go2.health.v1",
                    "battery_soc": 0.95,
                    "motor_temp_c": 35.0,
                    "fault": False,
                }
            )
        )
    )
    node._handle_motion_mode(
        SimpleNamespace(
            data=json.dumps(
                {
                    "schema": "tfg.go2.motion-mode.v1",
                    "mode": "ai",
                    "fault": False,
                }
            )
        )
    )
    raw_safe = state.readiness(target_mode="HARDWARE_MICRO_LAB")
    assert raw_safe["input_age_seconds"]["health"] == pytest.approx(0.5)
    assert raw_safe["input_age_seconds"]["motion_mode"] == pytest.approx(0.5)

    node._handle_motion_mode(
        SimpleNamespace(
            data=json.dumps(
                {
                    "schema": "tfg.go2.motion-mode.v1",
                    "mode": "damping",
                    "fault": False,
                }
            )
        )
    )
    assert (
        "motion_mode"
        in state.readiness(target_mode="HARDWARE_MICRO_LAB")["blocking_reasons"]
    )

    fault_status = _signed_telemetry_status(key_a, sequence=8)
    fault_unsigned = {
        name: json.loads(json.dumps(value))
        for name, value in fault_status.items()
        if name != "authority"
    }
    fault_unsigned["motion_safety_inputs_ready"] = False
    fault_unsigned["safety_snapshot"]["health"]["fault"] = True
    fault_unsigned["sources"]["low_state"]["valid"] = False
    fault_unsigned["sources"]["low_state"]["ready"] = False
    fault_unsigned["source_manifest"]["low_state"]["ready"] = False
    signed_fault = TelemetryAuthoritySigner(
        key_a, nonce_factory=lambda: "signed-health-fault"
    ).sign(fault_unsigned, sequence=8)
    node._handle_telemetry_status(SimpleNamespace(data=json.dumps(signed_fault)))
    node._handle_telemetry_status(
        SimpleNamespace(data=json.dumps(_signed_telemetry_status(key_a, sequence=9)))
    )

    blocked = state.readiness(target_mode="HARDWARE_MICRO_LAB")
    assert "robot_health" in blocked["blocking_reasons"]
    assert (
        node._telemetry_sequence_high_water[
            ("go2-telemetry-adapter", "telemetry-a", "1")
        ]
        == 9
    )


def test_inventory_subscription_qos_matches_perception_publisher() -> None:
    pytest.importorskip("rclpy")
    from perception_bridge.yolo26_perception_node import inventory_qos
    from rclpy.qos import DurabilityPolicy, ReliabilityPolicy

    subscriber = perception_inventory_qos()
    publisher = inventory_qos()

    assert subscriber.reliability == publisher.reliability
    assert subscriber.reliability == ReliabilityPolicy.RELIABLE
    assert subscriber.durability == publisher.durability
    assert subscriber.durability == DurabilityPolicy.TRANSIENT_LOCAL
    assert subscriber.depth == publisher.depth == 1


def test_external_rgbd_qos_matches_official_realsense_publisher() -> None:
    pytest.importorskip("rclpy")
    from perception_bridge.yolo26_perception_node import camera_input_qos
    from rclpy.qos import DurabilityPolicy, ReliabilityPolicy, qos_profile_sensor_data

    external = camera_input_qos(external_rgbd=True)
    co_located = camera_input_qos(external_rgbd=False)

    assert external.reliability == ReliabilityPolicy.RELIABLE
    assert external.durability == DurabilityPolicy.VOLATILE
    assert external.depth == 1
    assert co_located is qos_profile_sensor_data


def test_schema_less_lab_inventory_preserves_selected_object_id_at_ingress() -> None:
    from mock_hw.environment_discovery import discovery_inventory_for_scenario

    node = VoiceOrchestratorNode.__new__(VoiceOrchestratorNode)
    node.target_mode = "SIMULATION"
    node._perception_lock = threading.RLock()
    node._perception_inventory = None
    node._perception_received_monotonic = None
    node.get_logger = lambda: SimpleNamespace(warning=lambda _message: None)

    node._handle_perception_inventory(
        SimpleNamespace(
            data=json.dumps(discovery_inventory_for_scenario("lab_discovery"))
        )
    )

    inventory = node._perception_inventory
    assert inventory is not None
    assert inventory["schema"] == "tfg.perception.inventory.v1"
    resolution = resolve_authoritative_target(
        RuleIntentParser().parse("robot, busca la pelota naranja", source="test"),
        {"object_id": "discovery_ball_orange_1"},
        inventory,
        received_age_s=0.01,
        max_age_s=300.0,
        target_mode="SIMULATION",
        now=datetime.now(timezone.utc),
    )
    assert resolution.allowed is True
    assert resolution.parameters is not None
    assert resolution.parameters["object_id"] == "discovery_ball_orange_1"
    assert resolution.parameters["target_name"] == "discovery_ball_orange_1"


def test_schema_less_orbital_sim_inventory_is_normalized_and_authoritative() -> None:
    from mock_hw.environment_discovery import discovery_inventory_for_scenario

    raw = discovery_inventory_for_scenario("lab_discovery")
    raw.update(
        {
            "mode": "orbital_simulated_inventory",
            "source": "simulated_orbital_camera_ground_truth",
        }
    )
    for detection in raw["detections"]:
        detection["source"] = "simulated_orbital_camera_ground_truth"

    node = VoiceOrchestratorNode.__new__(VoiceOrchestratorNode)
    node.target_mode = "SIMULATION"
    node._perception_lock = threading.RLock()
    node._perception_inventory = None
    node._perception_received_monotonic = None
    node.get_logger = lambda: SimpleNamespace(warning=lambda _message: None)

    node._handle_perception_inventory(SimpleNamespace(data=json.dumps(raw)))

    inventory = node._perception_inventory
    assert inventory is not None
    assert inventory["schema"] == "tfg.perception.inventory.v1"
    assert inventory["source"] == "simulated_orbital_camera_ground_truth"
    resolution = resolve_authoritative_target(
        RuleIntentParser().parse("robot, busca la pelota naranja", source="test"),
        {"object_id": "discovery_ball_orange_1"},
        inventory,
        received_age_s=0.01,
        max_age_s=300.0,
        target_mode="SIMULATION",
        now=datetime.now(timezone.utc),
    )
    assert resolution.allowed is True
    assert resolution.parameters is not None
    assert resolution.parameters["object_id"] == "discovery_ball_orange_1"
    assert resolution.parameters["perception_source"] == (
        "simulated_orbital_camera_ground_truth"
    )


class _RecordingPublisher:
    def __init__(self) -> None:
        self.messages: list[object] = []

    def publish(self, message: object) -> None:
        self.messages.append(message)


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
                "stale": False,
                "observed_in_current_frame": True,
                "last_seen_age_s": 0.1,
                "frame_id": "map",
                "source": source,
                "spatial_validation": {
                    "source": source,
                    "modality": (
                        "external_rgbd_map"
                        if source == "yolo26_external_rgbd_map"
                        else "depth_tf"
                    ),
                    "status": "validated" if validated else "not_validated",
                    "motion_target_ready": validated,
                },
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


def _orbital_inventory(*, updated_at: datetime = NOW) -> dict[str, object]:
    inventory = _inventory(
        updated_at=updated_at,
        source="yolo26_external_rgbd_map",
    )
    detection = inventory["detections"][0]
    detection.update(
        {
            "stale": False,
            "observed_in_current_frame": True,
            "last_seen_age_s": 0.1,
            "frame_id": "map",
            "x_m": 1.3,
            "y_m": -0.5,
            "spatial_validation": {
                "source": "yolo26_external_rgbd_map",
                "modality": "external_rgbd_map",
                "status": "validated",
                "motion_target_ready": True,
            },
        }
    )
    return inventory


def _orbital_health(
    *,
    updated_at: datetime = NOW,
    profile: str = "HARDWARE_FULL_LAB",
) -> dict[str, object]:
    return {
        "schema": "tfg.perception.health.v1",
        "updated_at": updated_at.isoformat(),
        "profile": profile,
        "state": "READY",
        "motion_target_ready": True,
        "perception_not_ready": False,
        "blocks_motion_preparation": False,
        "signals": {
            "last_frame_age_s": 0.1,
            "calibration_valid": True,
            "tf_valid": True,
            "depth_valid": True,
        },
        "spatial_sources": {
            "depth": {
                "source_mode": "external_rgbd_map",
                "aligned": True,
                "fresh": True,
                "age_seconds": 0.1,
                "timestamps_synchronized": True,
                "external_calibration_valid": True,
            }
        },
    }


def _resolve(
    inventory: dict[str, object] | None,
    *,
    object_id: str = "ball_blue_1",
    target_mode: str = "SIMULATION",
    health: dict[str, object] | None = None,
    health_received_age_s: float | None = None,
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
        health=health,
        health_received_age_s=health_received_age_s,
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


def test_permissive_simulation_can_use_closed_catalog_without_inventory() -> None:
    command = RuleIntentParser().parse("robot, empuja la pelota naranja", source="test")

    resolution = resolve_authoritative_target(
        command,
        {},
        None,
        received_age_s=None,
        max_age_s=300.0,
        target_mode="SIMULATION",
        allow_simulation_catalog_fallback=True,
        now=NOW,
    )

    assert resolution.allowed is True
    assert resolution.parameters == {
        "target_name": "ball_orange",
        "object_class": "ball",
        "color": "",
        "perception_source": "deterministic_simulation_catalog",
        "perception_validated": False,
    }


def test_hardware_never_uses_simulation_catalog_fallback() -> None:
    command = RuleIntentParser().parse("robot, empuja la pelota naranja", source="test")

    resolution = resolve_authoritative_target(
        command,
        {},
        None,
        received_age_s=None,
        max_age_s=300.0,
        target_mode="HARDWARE_FULL_LAB",
        allow_simulation_catalog_fallback=True,
        now=NOW,
    )

    assert resolution.allowed is False
    assert "inventario perceptivo local" in str(resolution.reason)


def test_client_validation_and_unknown_object_id_cannot_authorize_motion() -> None:
    resolution = _resolve(_inventory(), object_id="client_invented_object")

    assert resolution.allowed is False
    assert "object_id" in str(resolution.reason)
    assert "observacion" in str(resolution.reason)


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


def test_hardware_accepts_explicit_coverage_recovery_for_non_orbital_3d() -> None:
    inventory = _inventory(source="depth_tf")

    health = _orbital_health()
    without_review = _resolve(
        inventory,
        target_mode="HARDWARE_FULL_LAB",
        health=health,
        health_received_age_s=0.1,
    )
    assert without_review.allowed is False
    assert "recuperacion de cobertura" in str(without_review.reason)

    inventory.update(
        {
            "scan_coverage_complete": True,
            "operator_accepted": True,
            "must_rescan": False,
        }
    )
    with_review = _resolve(
        inventory,
        target_mode="HARDWARE_FULL_LAB",
        health=health,
        health_received_age_s=0.1,
    )
    assert with_review.allowed is True


def test_hardware_orbital_rgbd_is_normal_authority_without_global_coverage() -> None:
    resolution = _resolve(
        _orbital_inventory(),
        target_mode="HARDWARE_FULL_LAB",
        health=_orbital_health(),
        health_received_age_s=0.1,
    )

    assert resolution.allowed is True
    assert resolution.parameters is not None
    assert resolution.parameters["perception_source"] == "yolo26_external_rgbd_map"


@pytest.mark.parametrize(
    "health",
    [
        None,
        {
            **_orbital_health(),
            "signals": {
                **_orbital_health()["signals"],
                "tf_valid": False,
            },
        },
    ],
)
def test_hardware_orbital_path_fails_closed_without_authoritative_health(
    health: dict[str, object] | None,
) -> None:
    resolution = _resolve(
        _orbital_inventory(),
        target_mode="HARDWARE_FULL_LAB",
        health=health,
        health_received_age_s=0.1 if health is not None else None,
    )

    assert resolution.allowed is False
    assert "salud espacial ROS" in str(resolution.reason)
    assert "giro 360" not in str(resolution.reason)


def test_go2_auxiliary_2d_source_never_authorizes_hardware_motion() -> None:
    inventory = _orbital_inventory()
    detection = inventory["detections"][0]
    detection["source"] = "go2_front_camera_2d"
    detection["spatial_validation"] = {
        "source": "go2_front_camera_2d",
        "modality": "none",
        "status": "validated",
        "motion_target_ready": True,
    }

    resolution = _resolve(
        inventory,
        target_mode="HARDWARE_FULL_LAB",
        health=_orbital_health(),
        health_received_age_s=0.1,
    )

    assert resolution.allowed is False
    assert "orbital_spatial_source" in str(resolution.reason)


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
    node._outcome_to_msg = lambda outcome, **_kwargs: outcome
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
    node._perception_health = _orbital_health(
        updated_at=datetime.now(timezone.utc),
        profile="HARDWARE_MICRO_LAB",
    )
    node._perception_health_received_monotonic = time.monotonic()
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
    assert "recuperacion de cobertura" in str(rejected.reason)


def test_orchestrator_uses_only_ros_inventory_and_health_for_orbital_authority() -> (
    None
):
    node = VoiceOrchestratorNode.__new__(VoiceOrchestratorNode)
    node.target_mode = "HARDWARE_FULL_LAB"
    node.perception_inventory_max_age_s = 5.0
    node._perception_lock = threading.RLock()
    node._perception_inventory = _orbital_inventory(
        updated_at=datetime.now(timezone.utc)
    )
    node._perception_received_monotonic = time.monotonic()
    node._perception_health = _orbital_health(updated_at=datetime.now(timezone.utc))
    node._perception_health_received_monotonic = time.monotonic()
    node._scan_review = {
        "scan_coverage_complete": False,
        "operator_accepted": False,
        "must_rescan": True,
        "inventory_updated_at": None,
    }
    command = RuleIntentParser().parse("robot, busca la pelota azul", source="test")

    resolution = node._resolve_command_target(
        command,
        {
            "object_id": "ball_blue_1",
            "perception_validated": True,
            "perception_source": "http_spoof",
        },
    )

    assert resolution.allowed is True
    assert resolution.parameters is not None
    assert resolution.parameters["perception_source"] == "yolo26_external_rgbd_map"


def test_invalid_ros_health_message_clears_orbital_authority() -> None:
    node = VoiceOrchestratorNode.__new__(VoiceOrchestratorNode)
    node._perception_lock = threading.RLock()
    node._perception_health = _orbital_health()
    node._perception_health_received_monotonic = time.monotonic()
    warnings: list[str] = []
    node.get_logger = lambda: SimpleNamespace(warning=warnings.append)

    node._handle_perception_health(
        SimpleNamespace(data=json.dumps({"schema": "client.health.claim"}))
    )

    assert node._perception_health is None
    assert node._perception_health_received_monotonic is None
    assert warnings and "invalida" in warnings[0]


def test_orchestrator_authenticates_live_safety_before_ros_publish() -> None:
    key = AuthorityKey("runtime", "1", b"S" * 32)
    now = datetime.now(timezone.utc)
    payload = {
        "schema": "tfg.go2.live-motion-safety.v1",
        "updated_at": now.isoformat(),
        "target_mode": "HARDWARE_MICRO_LAB",
        "movement_allowed": True,
        "navigation_allowed": True,
        "blocking_reasons": [],
        "navigation_blocking_reasons": [],
    }
    node = VoiceOrchestratorNode.__new__(VoiceOrchestratorNode)
    node.live_motion_safety = SimpleNamespace(
        readiness=lambda *, target_mode: {**payload, "target_mode": target_mode}
    )
    node.motion_safety_publisher = _RecordingPublisher()
    node.target_mode = "HARDWARE_MICRO_LAB"
    node._motion_safety_sequence = 100
    node._motion_safety_authority_error = None
    node._motion_safety_signer = LiveSafetyAuthoritySigner(
        key,
        producer_id="voice-orchestrator",
        nonce_factory=lambda: "orchestrator-safety-nonce",
        utc_clock=lambda: now,
    )

    node._publish_motion_safety_state()

    published = json.loads(node.motion_safety_publisher.messages[0].data)
    identity = LiveSafetyAuthorityVerifier(
        key,
        expected_producer_id="voice-orchestrator",
        utc_clock=lambda: now,
    ).verify(published)
    assert identity["sequence"] == 101
    assert published["movement_allowed"] is True


def test_orchestrator_without_signer_can_only_publish_blocking_safety() -> None:
    now = datetime.now(timezone.utc)
    node = VoiceOrchestratorNode.__new__(VoiceOrchestratorNode)
    node.live_motion_safety = SimpleNamespace(
        readiness=lambda *, target_mode: {
            "schema": "tfg.go2.live-motion-safety.v1",
            "updated_at": now.isoformat(),
            "target_mode": target_mode,
            "movement_allowed": True,
            "navigation_allowed": True,
            "blocking_reasons": [],
            "navigation_blocking_reasons": [],
        }
    )
    node.motion_safety_publisher = _RecordingPublisher()
    node.target_mode = "HARDWARE_MICRO_LAB"
    node._motion_safety_sequence = 1
    node._motion_safety_signer = None
    node._motion_safety_authority_error = "key unavailable"

    node._publish_motion_safety_state()

    published = json.loads(node.motion_safety_publisher.messages[0].data)
    assert published["movement_allowed"] is False
    assert published["navigation_allowed"] is False
    assert "live_safety_authority_unavailable" in published["blocking_reasons"]
    assert "authority" not in published
