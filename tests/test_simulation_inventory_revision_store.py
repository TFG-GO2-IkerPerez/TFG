from __future__ import annotations

from copy import deepcopy

from voice_gateway.scan_first import (
    SimulationInventoryRevisionStore,
    inventory_evidence_id,
)


def _inventory(
    revision: str = "revision-1",
    *,
    available: bool = True,
    detections: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    return {
        "updated_at": revision,
        "available": available,
        "mode": "semantic_inventory",
        "source": "simulation",
        "detections": (
            detections
            if detections is not None
            else [
                {"object_id": "ball-1", "object_class": "ball", "x_m": 1.0},
                {"object_id": "box-1", "object_class": "box", "x_m": 2.0},
            ]
        ),
    }


def test_unchanged_inventory_stays_ready() -> None:
    store = SimulationInventoryRevisionStore()
    inventory = _inventory()

    first = store.observe(inventory)
    second = store.observe(deepcopy(inventory))

    assert first["must_rescan"] is False
    assert second["must_rescan"] is False
    assert second["inventory_evidence_id"] == first["inventory_evidence_id"]


def test_revision_only_change_is_accepted_as_a_new_inventory() -> None:
    store = SimulationInventoryRevisionStore()

    assert store.observe(_inventory())["must_rescan"] is False
    result = store.observe(_inventory("revision-2"))

    assert result["must_rescan"] is False
    assert result["reason"] == "Nueva revision de inventario de simulacion recibida."


def test_same_revision_material_change_requires_rescan() -> None:
    store = SimulationInventoryRevisionStore()
    original = _inventory()
    changed = deepcopy(original)
    changed["detections"][0]["x_m"] = 1.25  # type: ignore[index]

    assert store.observe(original)["must_rescan"] is False
    result = store.observe(changed)

    assert result["must_rescan"] is True
    assert "cambio sin una nueva revision" in str(result["reason"])


def test_detection_order_does_not_change_stable_inventory_evidence() -> None:
    inventory = _inventory()
    reordered = deepcopy(inventory)
    reordered["detections"] = list(reversed(reordered["detections"]))  # type: ignore[index]

    assert inventory_evidence_id(reordered) == inventory_evidence_id(inventory)

    store = SimulationInventoryRevisionStore()
    assert store.observe(inventory)["must_rescan"] is False
    assert store.observe(reordered)["must_rescan"] is False


def test_unavailable_inventory_invalidates_until_a_new_revision() -> None:
    store = SimulationInventoryRevisionStore()
    inventory = _inventory()

    assert store.observe(inventory)["must_rescan"] is False
    unavailable = store.observe(_inventory(available=False))
    assert unavailable["must_rescan"] is True

    same_revision_available = store.observe(inventory)
    assert same_revision_available["must_rescan"] is True
    assert store.observe(_inventory("revision-2"))["must_rescan"] is False


def test_malformed_inventory_fails_closed_without_hashing_exception() -> None:
    malformed_inputs: list[object] = [
        None,
        {"updated_at": "revision-1", "available": True},
        {"updated_at": "revision-1", "available": True, "detections": "bad"},
        {
            "updated_at": "revision-1",
            "available": True,
            "detections": [{"object_id": object()}],
        },
        {
            "updated_at": "revision-1",
            "available": True,
            "detections": [{"object_id": "ok"}, "bad"],
        },
    ]

    for malformed in malformed_inputs:
        result = SimulationInventoryRevisionStore().observe(malformed)

        assert result["must_rescan"] is True
        assert result["inventory_evidence_id"] is None
