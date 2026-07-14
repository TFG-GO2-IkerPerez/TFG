from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_PATH = REPO_ROOT / "config/lab/go2_physical_stop_protocol.json"
HOST_STOP_PATH = REPO_ROOT / "scripts/stop_go2_lab_safe_voice.sh"


def test_go2_physical_stop_protocol_has_no_activation_effect() -> None:
    protocol = json.loads(PROTOCOL_PATH.read_text(encoding="utf-8"))
    assert protocol["version"] == "2026.06.go2-physical-stop-protocol-v2"
    assert protocol["status"] == "DOCUMENTATION_ONLY_NO_COMMANDS"
    assert protocol["safety_boundary"] == {
        "sends_robot_commands": False,
        "enables_publishers": False,
        "modifies_robot_cpu": False,
        "activation_effect": "none",
    }
    assert protocol["evidence_gate"] == "physical_stop_path_validated"
    assert any(
        "3 m x 3 m" in item and "1.2 m x 1.2 m" in item
        for item in protocol["prerequisites"]
    )


def test_host_stop_is_explicitly_not_a_physical_stop() -> None:
    source = HOST_STOP_PATH.read_text(encoding="utf-8")
    assert "NO es una parada fisica" in source
    assert "ros2 topic pub" not in source


def test_emergency_stop_scripts_have_no_gpu_reset_or_direct_ros_publish() -> None:
    for relative_path in (
        "scripts/tfg_emergency_stop.sh",
        "scripts/stop_go2_lab_safe_voice.sh",
        "scripts/stop_voice_nav2_demo.sh",
    ):
        source = (REPO_ROOT / relative_path).read_text(encoding="utf-8")
        assert "gpu-reset" not in source
        assert "nvidia-smi" not in source
        assert "ros2 topic pub" not in source
        assert "sanitize_environment" in source
        assert "timeout --kill-after" in source


def test_runtime_emits_only_canonical_unsigned_stopmove_to_fixed_bridge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from go2_bridge.command_bridge import (
        STRICT_STOP_ENVELOPE_FIELDS,
        validate_strict_stopmove_envelope,
    )
    from task_manager.runtime import GO2_BRIDGE_TOPIC, UnitreeRealRuntime

    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_MICRO_LAB")
    monkeypatch.setenv("TFG_GO2_COMMAND_TRANSPORT", "ros2_topic")
    monkeypatch.setenv(
        "TFG_GO2_COMMAND_AUDIT_LOG", str(tmp_path / "go2_commands.jsonl")
    )

    published: list[dict[str, object]] = []
    runtime = UnitreeRealRuntime()
    monkeypatch.setattr(runtime, "_publish_prepared_ros2_string", published.append)

    envelope = runtime.trigger_emergency_stop(command_id="emergency-contract-test")

    assert len(published) == 1
    bridge_envelope = published[0]
    assert set(bridge_envelope) == STRICT_STOP_ENVELOPE_FIELDS
    validate_strict_stopmove_envelope(bridge_envelope)
    assert envelope["topic"] == GO2_BRIDGE_TOPIC == "/tfg/go2/high_level_command"
    assert envelope["parameters"] == {"zero_motion": True, "clear_queue": True}
    assert envelope["vendor_routing"]["api_name"] == "StopMove"
    assert envelope["vendor_routing"]["api_id"] == 1003
    assert envelope["vendor_routing"]["is_stop"] is True
    assert "authority" not in envelope
    assert "signature" not in envelope
    assert "operator_authorization" not in envelope
