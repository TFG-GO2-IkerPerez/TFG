"""Tests offline del blindaje de movimiento real del Go2 (UnitreeRealRuntime).

Validan, SIN robot, la capa P0 anadida sobre el runtime real existente:
  * routing StopMove (la parada es StopMove, nunca Move(0,0,0));
  * allowlist de api Sport Mode por perfil (acrobacias/danzas bloqueadas);
  * dedupe de StopMove (no saturar el canal con 10 paradas/seg);
  * gate de movimiento por freshness de odometria (armable en laboratorio).

Todo es logica pura/inyectable: no toca la simulacion ni publica a ROS2.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
import yaml

from intent_parser import CommandAction, CommandTarget, HighLevelCommand
from task_manager.runtime import PERCEPTION_INVENTORY_TOPIC, UnitreeRealRuntime

REPO_ROOT = Path(__file__).resolve().parents[1]
ALLOWLIST_PATH = REPO_ROOT / "config/go2/action_allowlist.yaml"


def _audit_runtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **kwargs):
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
    return UnitreeRealRuntime(**kwargs)


# --------------------------------------------------------------------------- #
# 1. Routing StopMove vs Move                                                 #
# --------------------------------------------------------------------------- #
def test_real_stopmove_routing_zero_velocity_goes_to_stopmove(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    runtime = _audit_runtime(monkeypatch, tmp_path)

    result = runtime.execute_locomotion_gait(
        "move_forward", {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
    )

    routing = result["vendor_routing"]
    assert routing["api_name"] == "StopMove"
    assert routing["api_id"] == 1003
    assert routing["is_stop"] is True


def test_real_stopmove_routing_nonzero_velocity_goes_to_capped_move(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    runtime = _audit_runtime(monkeypatch, tmp_path)

    result = runtime.execute_locomotion_gait(
        "move_forward", {"vx": 0.9, "vy": 0.0, "vyaw": 2.0}
    )

    routing = result["vendor_routing"]
    assert routing["api_name"] == "Move"
    assert routing["api_id"] == 1008
    assert routing["is_stop"] is False
    # micro_lab capa: linear 0.12 m/s, angular 0.25 rad/s.
    assert routing["capped_velocity"]["vx"] == pytest.approx(0.12)
    assert routing["capped_velocity"]["vyaw"] == pytest.approx(0.25)
    assert routing["caps_applied"] is True


def test_real_stopmove_routing_emergency_is_immediate_stopmove(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Sin perfil real armado: la parada sigue permitida (allow_when_not_armed).
    runtime = _audit_runtime(monkeypatch, tmp_path)

    result = runtime.trigger_emergency_stop()

    routing = result["vendor_routing"]
    assert routing["api_name"] == "StopMove"
    assert routing["is_stop"] is True


def test_real_move_never_emits_zero_move_under_full_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Aun en full_lab, un Move de modulo cero se reescribe como StopMove.
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_FULL_LAB")
    runtime = _audit_runtime(monkeypatch, tmp_path)

    result = runtime.execute_locomotion_gait(
        "move", {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
    )

    assert result["vendor_routing"]["api_name"] == "StopMove"


# --------------------------------------------------------------------------- #
# 2. Reintentos de StopMove                                                   #
# --------------------------------------------------------------------------- #
def test_stopmove_burst_never_suppresses_a_safety_retry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clock_state = {"t": 0.0}
    runtime = _audit_runtime(monkeypatch, tmp_path, clock=lambda: clock_state["t"])

    sends: list[bool] = []
    for index in range(10):
        clock_state["t"] = index * 0.1
        result = runtime.trigger_emergency_stop()
        sends.append(bool(result["vendor_routing"]["physical_send"]))

    assert sends == [True] * 10


def test_stopmove_remains_sendable_independent_of_time_window(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clock_state = {"t": 0.0}
    runtime = _audit_runtime(monkeypatch, tmp_path, clock=lambda: clock_state["t"])

    first = runtime.trigger_emergency_stop()
    clock_state["t"] = 0.2
    immediate = runtime.trigger_emergency_stop()
    clock_state["t"] = 1.5  # fuera de la ventana de 1 s.
    after = runtime.trigger_emergency_stop()

    assert first["vendor_routing"]["physical_send"] is True
    assert immediate["vendor_routing"]["physical_send"] is True
    assert after["vendor_routing"]["physical_send"] is True


# --------------------------------------------------------------------------- #
# 3. Allowlist de api por perfil                                              #
# --------------------------------------------------------------------------- #
def test_real_api_allowlist_blocks_aggressive_tricks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_FULL_LAB")
    runtime = _audit_runtime(monkeypatch, tmp_path)

    with pytest.raises(RuntimeError, match="prohibida"):
        runtime.execute_locomotion_gait("front_flip", {"vx": 0.1})


def test_real_api_allowlist_blocks_action_outside_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    runtime = _audit_runtime(monkeypatch, tmp_path)

    # Sit no esta en la allowlist de micro_lab (y no es una parada). Sin vector
    # de velocidad mapea por nombre a la api Sit, que el perfil no permite.
    with pytest.raises(RuntimeError, match="no permitida"):
        runtime.execute_locomotion_gait("sit", {})


def test_real_api_allowlist_accepts_capped_move(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    runtime = _audit_runtime(monkeypatch, tmp_path)

    result = runtime.execute_locomotion_gait("move_forward", {"vx": 0.05})

    assert result["adapter_command_accepted"] is True
    assert result["vendor_routing"]["api_name"] == "Move"


def test_action_allowlist_yaml_pins_confirmed_api_ids() -> None:
    data = yaml.safe_load(ALLOWLIST_PATH.read_text(encoding="utf-8"))
    command_set = data["command_set"]
    assert command_set["api_ids"]["StopMove"] == 1003
    assert command_set["api_ids"]["Move"] == 1008
    assert command_set["verify_on_robot"] is True
    # Las acrobacias deben estar prohibidas duro.
    assert "FrontFlip" in data["hard_blocked"]
    assert "Dance1" in data["hard_blocked"]
    # safe_lab solo permite parar.
    assert data["profiles"]["safe_lab"]["allow"] == ["StopMove"]


# --------------------------------------------------------------------------- #
# 4. Gate de movimiento por freshness de odometria                           #
# --------------------------------------------------------------------------- #
def test_realtime_motion_gate_blocks_move_without_fresh_odom(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_REQUIRE_FRESH_ODOM", "1")
    monkeypatch.setenv("TFG_GO2_ODOM_MAX_AGE_S", "0.5")
    runtime = _audit_runtime(
        monkeypatch, tmp_path, odom_freshness_provider=lambda: None
    )

    with pytest.raises(RuntimeError, match="odometria"):
        runtime.execute_locomotion_gait("move_forward", {"vx": 0.1})


def test_realtime_motion_gate_blocks_move_with_stale_odom(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_REQUIRE_FRESH_ODOM", "1")
    monkeypatch.setenv("TFG_GO2_ODOM_MAX_AGE_S", "0.5")
    runtime = _audit_runtime(monkeypatch, tmp_path, odom_freshness_provider=lambda: 2.0)

    with pytest.raises(RuntimeError, match="obsoleta"):
        runtime.execute_locomotion_gait("move_forward", {"vx": 0.1})


def test_realtime_motion_gate_allows_stopmove_even_without_odom(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_REQUIRE_FRESH_ODOM", "1")
    runtime = _audit_runtime(
        monkeypatch, tmp_path, odom_freshness_provider=lambda: None
    )

    result = runtime.trigger_emergency_stop()

    assert result["vendor_routing"]["api_name"] == "StopMove"


def test_realtime_motion_gate_allows_move_with_fresh_odom(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_REQUIRE_FRESH_ODOM", "1")
    monkeypatch.setenv("TFG_GO2_ODOM_MAX_AGE_S", "0.5")
    runtime = _audit_runtime(monkeypatch, tmp_path, odom_freshness_provider=lambda: 0.1)

    result = runtime.execute_locomotion_gait("move_forward", {"vx": 0.1})

    assert result["vendor_routing"]["api_name"] == "Move"
    assert result["adapter_command_accepted"] is True


def test_motion_safety_snapshot_exposes_profile_and_gates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    runtime = _audit_runtime(monkeypatch, tmp_path)

    snapshot = runtime.snapshot()

    motion_safety = snapshot["motion_safety"]
    assert motion_safety["active_allowlist_profile"] == "micro_lab"
    assert "StopMove" in motion_safety["stop_routing"]
    assert motion_safety["command_set_verify_on_robot"] is True


# --------------------------------------------------------------------------- #
# 5. Escaneo 360 real por segmentos                                           #
# --------------------------------------------------------------------------- #
def test_environment_scan_builds_bounded_360_move_envelope(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    runtime = _audit_runtime(monkeypatch, tmp_path)

    result = runtime.execute_environment_scan(
        {"mode": "lidar_coverage", "total_yaw_rad": math.tau}
    )

    assert result["action"] == "explore_environment"
    assert result["parameters"]["scan_pattern"] == "in_place_360"
    assert result["parameters"]["bounded"] is True
    assert result["parameters"]["stop_after"] is True
    assert result["parameters"]["stop_after_each_segment"] is True
    assert result["parameters"]["perception_expected"] is True
    assert result["parameters"]["inventory_topic"] == PERCEPTION_INVENTORY_TOPIC
    assert PERCEPTION_INVENTORY_TOPIC == "/tfg/perception/detections"
    # micro_lab tiene 15 grados por tramo: un giro completo requiere 24 segmentos.
    assert result["parameters"]["segment_count"] == 24
    assert result["vendor_routing"]["api_name"] == "Move"
    assert result["vendor_routing"]["capped_velocity"]["vx"] == pytest.approx(0.0)
    assert result["vendor_routing"]["capped_velocity"]["vy"] == pytest.approx(0.0)
    assert result["vendor_routing"]["capped_velocity"]["vyaw"] == pytest.approx(0.25)


def test_environment_scan_is_used_by_high_level_dispatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    runtime = _audit_runtime(monkeypatch, tmp_path)
    command = HighLevelCommand(
        raw_text="explora el laboratorio",
        normalized_text="explora el laboratorio",
        action=CommandAction.EXPLORE_ENVIRONMENT,
        target=CommandTarget.TASK,
        parameters={
            "mode": "lidar_coverage",
            "total_yaw_rad": math.tau,
            "direction": "cw",
        },
    )

    result = runtime.execute(command)

    assert result["action"] == "explore_environment"
    assert result["parameters"]["scan_pattern"] == "in_place_360"
    assert result["parameters"]["vyaw"] < 0.0


def test_environment_scan_blocked_without_real_motion_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = _audit_runtime(monkeypatch, tmp_path)

    with pytest.raises(RuntimeError, match="Escaneo 360"):
        runtime.execute_environment_scan(
            {"mode": "lidar_coverage", "total_yaw_rad": math.tau}
        )


def test_environment_scan_respects_freshness_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "1")
    monkeypatch.setenv("TFG_GO2_REQUIRE_FRESH_ODOM", "1")
    runtime = _audit_runtime(
        monkeypatch, tmp_path, odom_freshness_provider=lambda: None
    )

    with pytest.raises(RuntimeError, match="odometria"):
        runtime.execute_environment_scan(
            {"mode": "lidar_coverage", "total_yaw_rad": math.tau}
        )


def test_environment_scan_defaults_to_static_orbital_observation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = _audit_runtime(monkeypatch, tmp_path)

    result = runtime.execute_environment_scan({"mode": "orbital_refresh"})

    assert result["category"] == "vision"
    assert result["parameters"]["camera_source"] == "external_orbital"
    assert result["parameters"]["requires_base_rotation"] is False
    assert result["physical_motion"] is False
    assert result["hardware_command_sent"] is False
    assert result["ros_command_published"] is False
    assert "vendor_routing" not in result


def test_environment_scan_rejects_implicit_rotation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = _audit_runtime(monkeypatch, tmp_path)

    with pytest.raises(RuntimeError, match="camara orbital sin girar por defecto"):
        runtime.execute_environment_scan({})
