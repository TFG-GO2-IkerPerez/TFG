from __future__ import annotations

import json
from pathlib import Path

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
