from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml


REPO = Path(__file__).resolve().parents[1]
CONFIGURE = REPO / "scripts" / "configure_ros_lab_network.sh"
COMPOSE = REPO / "compose" / "compose.yaml"


def _compose_services() -> dict[str, dict[str, object]]:
    document = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    return document["services"]


def test_voice_gateway_compose_bind_contract_preserves_dds_host_network() -> None:
    services = _compose_services()
    voice_services = {
        name: service
        for name, service in services.items()
        if name.startswith("voice-gateway-")
    }

    for name, service in voice_services.items():
        command = str(service["command"])
        if service.get("network_mode") == "host":
            assert "--host 127.0.0.1 --port 8000" in command, name
            assert "ports" not in service, name
        else:
            assert service["ports"] == ["127.0.0.1:8000:8000"], name
            assert "--host 0.0.0.0 --port 8000" in command, name

    assert services["ros-hw-stack"]["network_mode"] == "host"
    assert services["ros-hw-release"]["network_mode"] == "host"


@pytest.mark.parametrize(
    "relative_path",
    [
        "scripts/run_go2_lab_safe_voice.sh",
        "scripts/run_voice_nav2_demo.sh",
    ],
)
def test_voice_launchers_keep_local_emergency_stop_path(relative_path: str) -> None:
    source = (REPO / relative_path).read_text(encoding="utf-8")

    assert "127.0.0.1" in source
    assert "emergency_stop_sim.sh" in source or "stop_go2_lab_safe_voice.sh" in source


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
