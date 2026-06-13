"""Tests offline de los guards diferidos (P5): geofence sobre odom, precondicion
de modo de movimiento y gate de calidad de localizacion."""

from __future__ import annotations

import pytest

from task_manager.localization_quality_gate import LocalizationQualityGate
from task_manager.motion_mode_gate import MotionModeGate
from task_manager.odom_geofence import OdomGeofence


# --------------------------------------------------------------------------- #
# Geofence sobre odom                                                         #
# --------------------------------------------------------------------------- #
def test_geofence_contains_and_allows_inside() -> None:
    fence = OdomGeofence.square(1.5)  # area 3x3 m centrada en origen.
    assert fence.contains(0.0, 0.0) is True
    assert fence.allows_position(1.0, 1.0) is True
    assert fence.contains(2.0, 0.0) is False


def test_geofence_blocks_move_that_exits() -> None:
    fence = OdomGeofence.square(1.5)
    # Desde dentro, un movimiento que termina fuera se bloquea.
    assert fence.allows_move(1.4, 0.0, 0.3, 0.0) is False
    # Un movimiento que se queda dentro se permite.
    assert fence.allows_move(0.0, 0.0, 0.5, 0.5) is True


def test_geofence_blocks_all_when_already_outside() -> None:
    fence = OdomGeofence.square(1.5)
    # Ya fuera: no se permite avanzar (solo recuperar/parar fuera de este guard).
    assert fence.allows_move(2.0, 0.0, -0.5, 0.0) is False


def test_geofence_rejects_degenerate_polygon() -> None:
    with pytest.raises(ValueError):
        OdomGeofence(((0.0, 0.0), (1.0, 1.0)))


# --------------------------------------------------------------------------- #
# Precondicion de modo de movimiento                                          #
# --------------------------------------------------------------------------- #
def test_motion_mode_gate_requires_expected_mode() -> None:
    gate = MotionModeGate(required_mode="ai")
    assert gate.allows_motion() is False  # modo desconocido (None) -> fail-safe.
    gate.update("normal")
    assert gate.allows_motion() is False
    gate.update("ai")
    assert gate.allows_motion() is True


# --------------------------------------------------------------------------- #
# Gate de calidad de localizacion                                             #
# --------------------------------------------------------------------------- #
def test_localization_gate_blocks_low_or_unknown_quality() -> None:
    gate = LocalizationQualityGate(min_quality=0.6)
    assert gate.allows_navigation() is False  # None -> fail-safe.
    gate.update(0.4)
    assert gate.allows_navigation() is False
    gate.update(0.8)
    assert gate.allows_navigation() is True


def test_localization_gate_rejects_bad_threshold() -> None:
    with pytest.raises(ValueError):
        LocalizationQualityGate(min_quality=1.5)
