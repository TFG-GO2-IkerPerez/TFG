"""Tests offline de move_relative_safe (P1) en UnitreeRealRuntime."""

from __future__ import annotations

from pathlib import Path

import pytest

from task_manager.runtime import UnitreeRealRuntime


def _runtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str):
    monkeypatch.setenv("TFG_TARGET_MODE", mode)
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    monkeypatch.setenv("TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "cmd.jsonl"))
    return UnitreeRealRuntime()


def test_relative_move_clamps_forward_to_profile_limit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = _runtime(monkeypatch, tmp_path, "HARDWARE_MICRO_LAB")

    result = runtime.execute_relative_move(0.5, 0.0, 0.0)

    assert result["parameters"]["dx_m"] == pytest.approx(0.20)  # micro fwd cap.
    assert result["parameters"]["clamped_to_profile_limits"] is True
    assert result["parameters"]["bounded"] is True
    assert result["parameters"]["stop_after"] is True
    assert result["vendor_routing"]["api_name"] == "Move"
    assert result["vendor_routing"]["capped_velocity"]["vx"] == pytest.approx(0.12)


def test_relative_move_clamps_backward_and_turn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = _runtime(monkeypatch, tmp_path, "HARDWARE_MICRO_LAB")

    result = runtime.execute_relative_move(-0.5, 0.0, 1.0)

    assert result["parameters"]["dx_m"] == pytest.approx(-0.10)  # micro bwd cap.
    assert result["parameters"]["dyaw_rad"] == pytest.approx(0.262)  # micro turn cap.
    assert result["vendor_routing"]["api_name"] == "Move"


def test_relative_move_within_limits_is_not_clamped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = _runtime(monkeypatch, tmp_path, "HARDWARE_MICRO_LAB")

    result = runtime.execute_relative_move(0.1, 0.0, 0.0)

    assert result["parameters"]["dx_m"] == pytest.approx(0.1)
    assert result["parameters"]["clamped_to_profile_limits"] is False
    assert result["vendor_routing"]["api_name"] == "Move"


def test_relative_move_zero_routes_to_stopmove(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = _runtime(monkeypatch, tmp_path, "HARDWARE_MICRO_LAB")

    result = runtime.execute_relative_move(0.0, 0.0, 0.0)

    assert result["vendor_routing"]["api_name"] == "StopMove"


def test_relative_move_blocked_without_real_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = _runtime(monkeypatch, tmp_path, "SIMULATION")

    with pytest.raises(RuntimeError, match="no habilitado"):
        runtime.execute_relative_move(0.1, 0.0, 0.0)


def test_relative_move_respects_freshness_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REQUIRE_FRESH_ODOM", "1")
    monkeypatch.setenv("TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "cmd.jsonl"))
    runtime = UnitreeRealRuntime(odom_freshness_provider=lambda: None)

    with pytest.raises(RuntimeError, match="odometria"):
        runtime.execute_relative_move(0.1, 0.0, 0.0)
