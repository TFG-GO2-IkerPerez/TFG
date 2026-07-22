from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
NODE_REGRESSION = REPO_ROOT / "tests" / "test_control_runtime_speech.mjs"


def test_control_runtime_speech_node_regression() -> None:
    node = shutil.which("node") or str(Path.home() / ".local" / "bin" / "node")

    result = subprocess.run(
        [node, str(NODE_REGRESSION)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "control runtime speech VM regression: PASS" in result.stdout
