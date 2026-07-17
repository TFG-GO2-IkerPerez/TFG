from __future__ import annotations

from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
INTERFACE_ROOT = REPO_ROOT / "ros2_ws/src/interfaces/go2_d1_interfaces"
SERVICE_PATH = INTERFACE_ROOT / "srv/SubmitHighLevelCommand.srv"
CMAKE_PATH = INTERFACE_ROOT / "CMakeLists.txt"
GENERATED_REQUEST_PATH = (
    REPO_ROOT
    / "ros2_ws/build/go2_d1_interfaces/rosidl_generator_py/go2_d1_interfaces/srv"
    / "_submit_high_level_command.py"
)


def test_submit_request_declares_operator_authorization() -> None:
    request, _ = SERVICE_PATH.read_text(encoding="utf-8").split("---", maxsplit=1)
    assert "string operator_authorization_json" in request


def test_submit_service_is_registered_for_rosidl_generation() -> None:
    assert '"srv/SubmitHighLevelCommand.srv"' in CMAKE_PATH.read_text(encoding="utf-8")


def test_generated_python_request_exposes_operator_authorization_json() -> None:
    if not GENERATED_REQUEST_PATH.is_file():
        pytest.skip(
            "Generated ROS interface is unavailable; source and CMake contracts "
            "remain covered."
        )
    generated_source = GENERATED_REQUEST_PATH.read_text(encoding="utf-8")
    assert "'_operator_authorization_json'" in generated_source
    assert "'operator_authorization_json': 'string'" in generated_source
    assert (
        "self.operator_authorization_json = kwargs.get('operator_authorization_json', str())"
        in generated_source
    )
    assert "def operator_authorization_json(self):" in generated_source
