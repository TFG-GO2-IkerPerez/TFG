from __future__ import annotations

from datetime import datetime, timedelta, timezone

from voice_gateway.perception_events import (
    PerceptionHealthStore,
    PerceptionInventoryStore,
)
from voice_gateway.scan_first import scan_gate_decision


class _ManualTime:
    def __init__(self) -> None:
        self.wall = datetime(2026, 7, 15, 10, 0, tzinfo=timezone.utc)
        self.monotonic = 100.0

    def now(self) -> datetime:
        return self.wall

    def clock(self) -> float:
        return self.monotonic

    def advance(self, seconds: float) -> None:
        self.wall += timedelta(seconds=seconds)
        self.monotonic += seconds


def _ready_payload(now: datetime, *, profile: str) -> dict[str, object]:
    return {
        "schema": "tfg.perception.health.v1",
        "updated_at": now.isoformat(),
        "received_at": "1999-01-01T00:00:00+00:00",
        "profile": profile,
        "state": "ready",
        "motion_target_ready": True,
        "perception_not_ready": False,
        "reasons": [],
    }


def _hardware_inventory(now: datetime) -> dict[str, object]:
    return {
        "updated_at": now.isoformat(),
        "available": True,
        "source": "lidar_fusion",
        "requires_real_perception_replacement": False,
        "detections": [
            {
                "source": "lidar_fusion",
                "localized": True,
                "validated": True,
                "stale": False,
                "motion_target_ready": True,
            }
        ],
        "summary": {"motion_ready_count": 1},
    }


def test_health_store_overrides_received_at_and_expires_ready_snapshot() -> None:
    manual = _ManualTime()
    store = PerceptionHealthStore(
        ttl_seconds=5.0,
        target_mode="HARDWARE_MICRO_LAB",
        clock=manual.clock,
        now=manual.now,
    )

    fresh = store.update(_ready_payload(manual.now(), profile="HARDWARE_MICRO_LAB"))

    assert fresh["received_at"] == manual.now().isoformat()
    assert fresh["valid"] is True
    assert fresh["motion_target_ready"] is True

    manual.advance(5.1)
    stale = store.snapshot()
    assert stale["valid"] is False
    assert stale["stale"] is True
    assert stale["state"] == "unavailable"
    assert stale["motion_target_ready"] is False
    assert stale["perception_not_ready"] is True


def test_health_store_replaces_ready_with_malformed_fail_closed_snapshot() -> None:
    manual = _ManualTime()
    store = PerceptionHealthStore(
        target_mode="HARDWARE_MICRO_LAB",
        clock=manual.clock,
        now=manual.now,
    )
    assert (
        store.update(_ready_payload(manual.now(), profile="HARDWARE_MICRO_LAB"))[
            "valid"
        ]
        is True
    )

    malformed = store.update(
        {
            "schema": "unexpected.health.v9",
            "updated_at": "not-a-timestamp",
            "profile": "HARDWARE_MICRO_LAB",
            "state": "ready",
            "motion_target_ready": "true",
            "perception_not_ready": False,
            "reasons": [],
        }
    )

    assert malformed["valid"] is False
    assert malformed["state"] == "unavailable"
    assert malformed["motion_target_ready"] is False
    assert any("Schema" in reason for reason in malformed["reasons"])
    assert any("updated_at" in reason for reason in malformed["reasons"])


def test_health_store_rejects_target_profile_mismatch() -> None:
    manual = _ManualTime()
    store = PerceptionHealthStore(
        target_mode="HARDWARE_MICRO_LAB",
        clock=manual.clock,
        now=manual.now,
    )

    mismatch = store.update(_ready_payload(manual.now(), profile="HARDWARE_FULL_LAB"))

    assert mismatch["valid"] is False
    assert mismatch["target_profile_consistent"] is False
    assert mismatch["motion_target_ready"] is False


def test_hardware_scan_gate_rejects_stale_malformed_and_wrong_profile_health() -> None:
    now = datetime.now(timezone.utc)
    inventory = _hardware_inventory(now)
    stale = _ready_payload(now - timedelta(seconds=6), profile="HARDWARE_MICRO_LAB")
    stale["received_at"] = (now - timedelta(seconds=6)).isoformat()
    malformed = _ready_payload(now, profile="HARDWARE_MICRO_LAB")
    malformed["schema"] = "unexpected.health.v9"
    wrong_profile = _ready_payload(now, profile="HARDWARE_FULL_LAB")

    for health in (stale, malformed, wrong_profile):
        decision = scan_gate_decision(
            "approach_marker",
            inventory=inventory,
            health=health,
            target_mode="HARDWARE_MICRO_LAB",
            scenario="lab_discovery",
            scan_coverage_complete=True,
            operator_accepted=True,
        )

        assert decision is not None
        assert decision.allowed is False
        assert decision.scan_ready is False


def test_simulation_scan_gate_remains_independent_from_health_contract() -> None:
    now = datetime.now(timezone.utc)
    decision = scan_gate_decision(
        "approach_marker",
        inventory={
            "updated_at": now.isoformat(),
            "available": True,
            "detections": [{"object_id": "simulated_object"}],
            "summary": {"motion_ready_count": 1},
        },
        health={"state": "ready", "motion_target_ready": "legacy"},
        target_mode="SIMULATION",
        scenario="lab_discovery",
    )

    assert decision is not None
    assert decision.allowed is True
    assert decision.scan_ready is True


def test_orbital_ground_truth_is_motion_ready_only_in_simulation() -> None:
    payload = {
        "schema": "tfg.perception.inventory.v1",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "available": True,
        "source": "simulated_orbital_camera_ground_truth",
        "requires_real_perception_replacement": True,
        "detections": [
            {
                "object_id": "ball_orange_1",
                "object_class": "ball",
                "source": "simulated_orbital_camera_ground_truth",
                "localized": True,
                "validated": True,
                "motion_target_ready": True,
                "stale": False,
                "observed_in_current_frame": True,
                "x_m": 1.2,
                "y_m": 0.3,
                "approach_goal": {"x_m": 0.7, "y_m": 0.2, "yaw_deg": 10.0},
            }
        ],
    }

    simulation = PerceptionInventoryStore(target_mode="SIMULATION")
    hardware = PerceptionInventoryStore(target_mode="HARDWARE_MICRO_LAB")
    simulation.update(payload)
    hardware.update(payload)
    simulation_ready = simulation.snapshot()
    hardware_closed = hardware.snapshot()

    assert simulation_ready["detections"][0]["motion_target_ready"] is True
    assert simulation_ready["summary"]["motion_ready_count"] == 1
    assert hardware_closed["detections"][0]["motion_target_ready"] is False
    assert hardware_closed["summary"]["motion_ready_count"] == 0
    assert hardware_closed["requires_real_perception_replacement"] is True
