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


def test_network_profile_respects_custom_environment_path(tmp_path: Path) -> None:
    environment = os.environ.copy()
    environment["HOME"] = str(tmp_path)
    custom_profile = tmp_path / "runtime" / "go2.env"
    environment["TFG_ROS_LAB_ENV"] = str(custom_profile)

    subprocess.run(
        [str(CONFIGURE), "--interface", "lo", "--domain", "42"],
        cwd=REPO,
        env=environment,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    assert custom_profile.is_file()
    assert "export TFG_GO2_INTERFACE=lo" in custom_profile.read_text(encoding="utf-8")


def test_network_profile_rejects_invalid_ros_domain(tmp_path: Path) -> None:
    environment = os.environ.copy()
    environment["HOME"] = str(tmp_path)

    result = subprocess.run(
        [str(CONFIGURE), "--interface", "lo", "--domain", "999"],
        cwd=REPO,
        env=environment,
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    assert result.returncode == 1
    assert "entre 0 y 232" in result.stderr
