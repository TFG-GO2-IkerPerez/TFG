"""Tests offline del diagnostico read-only del Go2 (reusa los guards reales)."""

from __future__ import annotations

from go2_diagnostics import diagnose


def test_healthy_snapshot_is_pass_and_motion_ready() -> None:
    r = diagnose(battery_soc=0.9, motor_temp_c=40.0, fault=False, link_age_s=0.1)
    assert r["overall"] == "PASS"
    assert r["motion_ready"] is True
    assert r["link"]["state"] == "connected"


def test_low_battery_is_fail_and_blocks_motion() -> None:
    r = diagnose(battery_soc=0.10, motor_temp_c=40.0, link_age_s=0.1)
    assert r["overall"] == "FAIL"
    assert r["motion_ready"] is False
    assert any("bateria" in reason for reason in r["blocking_reasons"])


def test_warning_battery_is_warn_but_still_ready() -> None:
    r = diagnose(battery_soc=0.20, motor_temp_c=40.0, link_age_s=0.1)
    assert r["overall"] == "WARN"
    assert r["motion_ready"] is True
    assert r["warnings"]


def test_stale_link_is_fail() -> None:
    r = diagnose(battery_soc=0.9, motor_temp_c=40.0, link_age_s=2.0)
    assert r["overall"] == "FAIL"
    assert r["motion_ready"] is False
    assert r["link"]["state"] == "lost"


def test_missing_link_blocks_motion() -> None:
    r = diagnose(battery_soc=0.9, motor_temp_c=40.0, link_age_s=None)
    assert r["motion_ready"] is False
    assert r["link"]["state"] == "lost"


def test_fault_is_fail() -> None:
    r = diagnose(battery_soc=0.9, motor_temp_c=40.0, fault=True, link_age_s=0.1)
    assert r["overall"] == "FAIL"
    assert r["motion_ready"] is False
