from __future__ import annotations

import os
import subprocess
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
CONFIGURE = REPO / "scripts" / "configure_ros_lab_network.sh"


def test_network_profile_persists_selected_go2_interface(tmp_path: Path) -> None:
    environment = os.environ.copy()
    environment["HOME"] = str(tmp_path)
    output = tmp_path / "cyclonedds.xml"

    subprocess.run(
        [
            str(CONFIGURE),
            "--interface",
            "lo",
            "--domain",
            "7",
            "--output",
            str(output),
        ],
        cwd=REPO,
        env=environment,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    profile = (tmp_path / ".config" / "tfg" / "ros_lab.env").read_text(encoding="utf-8")
    assert "export TFG_GO2_INTERFACE=lo" in profile
    assert "export ROS_DOMAIN_ID=7" in profile
    assert f"export CYCLONEDDS_URI={output.resolve().as_uri()}" in profile
    assert 'name="lo"' in output.read_text(encoding="utf-8")
