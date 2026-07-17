from __future__ import annotations

import pytest

from tools.run_semantic_campaign_guard import (
    build_campaign_command,
    pause_reason,
)


def test_guard_builds_resumable_dev_only_campaign_command() -> None:
    command = build_campaign_command("hri-qwen3-1.7b-v5", "final")

    assert command[-2:] == ["--execute", "--resume"]
    assert command[command.index("--profile") + 1] == "final"
    assert "--allow-holdout" not in command
    with pytest.raises(ValueError, match="campaign"):
        build_campaign_command("../escape", "final")
    with pytest.raises(ValueError, match="profile"):
        build_campaign_command("valid", "unknown")


def test_guard_pauses_only_for_power_or_high_temperature() -> None:
    assert pause_reason(ac_online=False, temperature_c=40, limit_c=86) == (
        "ac_power_offline"
    )
    assert pause_reason(ac_online=True, temperature_c=86, limit_c=86) == (
        "gpu_temperature_86c"
    )
    assert pause_reason(ac_online=True, temperature_c=85, limit_c=86) is None
    assert pause_reason(ac_online=None, temperature_c=None, limit_c=86) is None
