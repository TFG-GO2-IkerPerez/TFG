from __future__ import annotations

import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SMOKE = REPO_ROOT / "scripts" / "smoke_simulation_stress_recovery_live.sh"


def _source() -> str:
    return SMOKE.read_text(encoding="utf-8")


def test_stress_recovery_smoke_is_live_simulation_only_and_bounded() -> None:
    source = _source()

    assert source.startswith("#!/usr/bin/env bash\nset -euo pipefail\n")
    assert "var/voice_nav2_demo/latest/runtime.env" in source
    assert 'source "$repo_root/scripts/source_active_simulation_env.sh"' in source
    assert '[[ "${ROS_DOMAIN_ID:-}" == "42" ]]' in source
    assert '[[ "${ROS_LOCALHOST_ONLY:-}" == "1" ]]' in source
    assert '[[ "${CYCLONEDDS_URI##*/}" == "cyclonedds-local.xml" ]]' in source
    assert "TFG_STRESS_RECOVERY_TOTAL_TIMEOUT_S" in source
    assert "TFG_STRESS_RECOVERY_FAILURE_TIMEOUT_S" in source
    assert "TFG_STRESS_RECOVERY_SAFE_COMMAND_TIMEOUT_S" in source
    assert "failure_timeout_s + recovery_timeout_s < total_timeout_s" in source
    assert "timeout --foreground --kill-after=8s" in source
    assert "run_voice_nav2_demo.sh" not in source
    assert "stop_voice_nav2_demo.sh" not in source
    for real_flag in (
        "TFG_GO2_REAL_MOTION_ENABLE",
        "TFG_GO2_REAL_NAV_ENABLE",
        "TFG_GO2_REAL_ARM_ENABLE",
        "TFG_GO2_REAL_FULL_ENABLE",
    ):
        assert real_flag in source


def test_stress_recovery_smoke_requires_terminal_failure_then_safe_recovery() -> None:
    source = _source()

    assert 'EXPECTED_SCENARIO = "lab_stress"' in source
    assert 'inventory.get("scenario") != EXPECTED_SCENARIO' in source
    assert 'submit("robot, navega a x 2.55 y 2.65")' in source
    assert 'blocked_phase not in {"failed", "blocked"}' in source
    assert 'blocked_terminal.get("can_accept_normal_command") is not True' in source
    assert 'submit("robot, vuelve a casa")' in source
    assert 'safe_terminal.get("phase") != "completed"' in source
    assert 'safe_terminal.get("can_accept_normal_command") is not True' in source
    assert "/api/runtime/action-state" in source
    assert "/api/runtime-contract" in source
    assert "/api/perception/inventory" in source
    assert "/api/text-command" in source
    assert '"allow_preempt": allow_preempt' in source


def test_stress_recovery_smoke_has_valid_bash_syntax() -> None:
    subprocess.run(["bash", "-n", str(SMOKE)], check=True, cwd=REPO_ROOT)
