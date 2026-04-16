from __future__ import annotations

import importlib.util
from pathlib import Path
import sys


MODULE_PATH = Path(__file__).resolve().parents[1] / "tools" / "run_mock_scenarios.py"
TOOLS_DIR = str(MODULE_PATH.parent)
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)
SPEC = importlib.util.spec_from_file_location("run_mock_scenarios", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_resolve_runtime_paths_uses_repo_defaults_when_status_payload_is_legacy(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(MODULE, "repo_root", lambda: tmp_path)

    activity_root, command_log_path = MODULE._resolve_runtime_paths({})

    assert activity_root == tmp_path / "var" / "voice_gateway_activity"
    assert command_log_path == tmp_path / "var" / "mock_hw" / "command_log.jsonl"


def test_resolve_runtime_paths_maps_workspace_paths_to_host_paths(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(MODULE, "repo_root", lambda: tmp_path)

    activity_root, command_log_path = MODULE._resolve_runtime_paths(
        {
            "activity_root": "/workspace/var/voice_gateway_activity",
            "command_log_path": "/workspace/var/mock_hw/command_log.jsonl",
        }
    )

    assert activity_root == tmp_path / "var" / "voice_gateway_activity"
    assert command_log_path == tmp_path / "var" / "mock_hw" / "command_log.jsonl"
