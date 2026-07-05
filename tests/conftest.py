from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ROS2_SRC_ROOT = REPO_ROOT / "ros2_ws" / "src"


def _prepend_import_path(path: Path) -> None:
    resolved = str(path.resolve())
    if resolved not in sys.path:
        sys.path.insert(0, resolved)


for setup_file in ROS2_SRC_ROOT.glob("*/*/setup.py"):
    _prepend_import_path(setup_file.parent)

for setup_file in ROS2_SRC_ROOT.glob("*/*/*/setup.py"):
    _prepend_import_path(setup_file.parent)

_prepend_import_path(REPO_ROOT / "tools")

os.environ.setdefault("TFG_REPO_ROOT", str(REPO_ROOT))
os.environ.setdefault("VOICE_GATEWAY_TRANSCRIBER", "mock")
os.environ.setdefault("VOICE_GATEWAY_USE_ROS_ORCHESTRATOR", "0")
os.environ.setdefault("TFG_SCAN_FIRST_REQUIRED", "0")
os.environ.setdefault(
    "VOICE_GATEWAY_ACTIVITY_ROOT",
    str(REPO_ROOT / "var" / "voice_gateway_activity"),
)
os.environ.setdefault(
    "VOICE_GATEWAY_DIAGNOSTICS_ROOT",
    str(REPO_ROOT / "var" / "diagnostics"),
)
