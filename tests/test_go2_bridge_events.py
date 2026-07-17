from __future__ import annotations

from voice_gateway.go2_bridge_events import Go2BridgeStateStore


def test_go2_bridge_store_accepts_contract_and_expires_truth() -> None:
    now = {"value": 10.0}
    store = Go2BridgeStateStore(max_age_s=1.0, clock=lambda: now["value"])
    store.update(
        {
            "schema": "tfg.go2.command_bridge.status.v1",
            "state": "dispatched_unconfirmed",
            "backend": "sdk2",
            "command_id": "bridge-1",
        }
    )

    assert store.snapshot()["state"]["state"] == "dispatched_unconfirmed"
    store.update(
        {
            "schema": "tfg.go2.command_bridge.status.v1",
            "state": "ready",
            "backend": "sdk2",
        }
    )
    assert store.snapshot()["last_command"]["state"] == "dispatched_unconfirmed"

    now["value"] = 11.1
    stale = store.snapshot()
    assert stale["available"] is False
    assert stale["state"] == {}


def test_go2_bridge_store_ignores_unknown_schema() -> None:
    store = Go2BridgeStateStore()
    store.update({"schema": "unknown", "state": "completed"})

    assert store.snapshot()["available"] is False
