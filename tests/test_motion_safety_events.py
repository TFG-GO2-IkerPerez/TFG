from __future__ import annotations

from voice_gateway.motion_safety_events import MotionSafetyStateStore


def test_motion_safety_store_expires_permission_instead_of_caching_it() -> None:
    now = {"value": 10.0}
    store = MotionSafetyStateStore(max_age_s=1.0, clock=lambda: now["value"])
    store.update(
        {
            "schema": "tfg.go2.live-motion-safety.v1",
            "movement_allowed": True,
            "target_mode": "HARDWARE_MICRO_LAB",
        }
    )

    fresh = store.snapshot()
    assert fresh["available"] is True
    assert fresh["state"]["movement_allowed"] is True

    now["value"] = 11.1
    stale = store.snapshot()
    assert stale["available"] is False
    assert stale["state"] == {}
    assert stale["reason"] == "motion_safety_state_missing_or_stale"
