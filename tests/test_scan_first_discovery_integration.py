"""Integracion scan-first end-to-end de simulacion (a nivel de contrato).

Recorre la cadena real de tres paquetes sin ROS:
  mock_hw.environment_discovery  (verdad de lab_discovery, barrido 360)
    -> voice_gateway.perception_events.normalize_inventory  (lo que ve el gateway)
    -> perception_bridge.scan_gate  (la puerta que habilita voz/grafo)

Demuestra: antes del barrido las acciones sobre objetos estan bloqueadas; tras un
barrido con inventario util y fresco, se habilitan. Offline.
"""

from __future__ import annotations

from mock_hw.environment_discovery import (
    discovery_inventory_for_scenario,
    invalidated_discovery_inventory_for_scenario,
)
from perception_bridge.scan_gate import (
    gate_action,
    is_scan_ready,
    scan_inputs_from_inventory,
)
from voice_gateway.perception_events import (
    default_perception_inventory,
    normalize_inventory,
)


def test_pre_scan_blocks_object_actions() -> None:
    # Estado del gateway antes de cualquier barrido: inventario por defecto.
    pre_scan = default_perception_inventory()
    inputs = scan_inputs_from_inventory(pre_scan, inventory_age_s=0.0)
    assert is_scan_ready(inputs) is False
    decision = gate_action("find_visual_target", inputs)
    assert decision.allowed is False
    assert decision.suggested_action == "explore_environment"
    # Pero seguridad/observacion/barrido siguen disponibles.
    assert gate_action("explore_environment", inputs).allowed is True
    assert gate_action("report_status", inputs).allowed is True


def test_after_360_scan_inventory_opens_the_gate(monkeypatch) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")
    # 1) El barrido 360 produce la verdad semantica de lab_discovery.
    raw = discovery_inventory_for_scenario("lab_discovery")
    assert raw["detections"], "el barrido debe descubrir objetos"
    # 2) El gateway normaliza ese inventario (lo que consumiria el HRI).
    normalized = normalize_inventory(raw)
    assert normalized["available"] is True
    assert normalized["detection_count"] == len(raw["detections"])
    # 3) La puerta scan-first se abre (sim: no exige localizadas) con edad fresca.
    inputs = scan_inputs_from_inventory(normalized, inventory_age_s=1.0)
    assert is_scan_ready(inputs) is True
    for action in ("find_visual_target", "approach_marker", "take_snapshot"):
        assert gate_action(action, inputs).allowed is True, action


def test_rescan_invalidates_retained_inventory_until_new_revision(monkeypatch) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")
    first = normalize_inventory(
        discovery_inventory_for_scenario(
            "lab_discovery",
            updated_at="2026-07-15T10:00:00.000001+00:00",
        )
    )
    assert is_scan_ready(scan_inputs_from_inventory(first, inventory_age_s=1.0)) is True

    invalidated = normalize_inventory(
        invalidated_discovery_inventory_for_scenario(
            "lab_discovery",
            updated_at="2026-07-15T10:00:01.000001+00:00",
            scan_state="scanning",
            reason="Nuevo reconocimiento en curso.",
        )
    )
    assert invalidated["updated_at"] != first["updated_at"]
    assert invalidated["available"] is False
    assert invalidated["detections"] == []
    retained_ttl_inputs = scan_inputs_from_inventory(
        invalidated,
        inventory_age_s=299.0,
    )
    assert is_scan_ready(retained_ttl_inputs) is False
    assert gate_action("find_visual_target", retained_ttl_inputs).allowed is False

    rescanned = normalize_inventory(
        discovery_inventory_for_scenario(
            "lab_discovery",
            updated_at="2026-07-15T10:00:02.000001+00:00",
        )
    )
    assert rescanned["updated_at"] not in {
        first["updated_at"],
        invalidated["updated_at"],
    }
    assert (
        gate_action(
            "find_visual_target",
            scan_inputs_from_inventory(rescanned, inventory_age_s=1.0),
        ).allowed
        is True
    )


def test_scanned_inventory_without_age_is_fail_closed(monkeypatch) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "7")
    normalized = normalize_inventory(discovery_inventory_for_scenario("lab_discovery"))
    # Sin edad conocida, aunque haya inventario, no se considera fresco.
    inputs = scan_inputs_from_inventory(normalized)
    assert is_scan_ready(inputs) is False
    assert gate_action("push_object", inputs).allowed is False


def test_hardware_profile_requires_validated_detections(monkeypatch) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "11")
    normalized = normalize_inventory(discovery_inventory_for_scenario("lab_discovery"))
    # En hardware exigimos detecciones validadas; la verdad de sim las marca
    # validadas (confianza alta, no ambiguas), asi que tambien abre.
    inputs = scan_inputs_from_inventory(
        normalized, inventory_age_s=1.0, require_localized=True
    )
    assert inputs.localized_count > 0
    assert inputs.validated_count > 0
    assert is_scan_ready(inputs) is True
