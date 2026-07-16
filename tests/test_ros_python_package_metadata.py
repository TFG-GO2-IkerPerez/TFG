from __future__ import annotations

import ast
from pathlib import Path
from xml.etree import ElementTree


REPO_ROOT = Path(__file__).resolve().parents[1]

PACKAGE_ROOTS = {
    "task_manager": REPO_ROOT / "ros2_ws/src/core/task_manager",
    "voice_gateway": REPO_ROOT / "ros2_ws/src/apps/voice_gateway",
    "go2_bridge": REPO_ROOT / "ros2_ws/src/bridges/go2_bridge",
}


def _exec_dependencies(package_name: str) -> set[str]:
    root = PACKAGE_ROOTS[package_name]
    tree = ElementTree.parse(root / "package.xml")
    return {
        element.text.strip()
        for element in tree.getroot().findall("exec_depend")
        if element.text and element.text.strip()
    }


def _setup_keywords(package_name: str) -> dict[str, ast.AST]:
    setup_path = PACKAGE_ROOTS[package_name] / "setup.py"
    tree = ast.parse(setup_path.read_text(encoding="utf-8"), filename=str(setup_path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id == "setup":
            return {
                keyword.arg: keyword.value
                for keyword in node.keywords
                if keyword.arg is not None
            }
    raise AssertionError(f"setup() call not found in {setup_path}")


def _literal_setup_value(package_name: str, key: str) -> object | None:
    value = _setup_keywords(package_name).get(key)
    return None if value is None else ast.literal_eval(value)


def test_target_package_manifests_are_well_formed_and_declare_ros_dependencies() -> (
    None
):
    expected = {
        "task_manager": {
            "rclpy",
            "nav_msgs",
            "sensor_msgs",
            "std_msgs",
            "go2_bridge",
            "python3-yaml",
        },
        "voice_gateway": {"rclpy", "geometry_msgs", "std_msgs", "go2_bridge"},
        "go2_bridge": {
            "launch",
            "launch_ros",
            "nav_msgs",
            "pointcloud_to_laserscan",
            "rclpy",
            "sensor_msgs",
            "std_msgs",
            "unitree_go",
        },
    }

    for package_name, required in expected.items():
        ElementTree.parse(PACKAGE_ROOTS[package_name] / "package.xml")
        assert required <= _exec_dependencies(package_name)


def test_python_metadata_declares_yaml_and_keeps_sdk2_external() -> None:
    requirements = _literal_setup_value("task_manager", "install_requires")
    assert isinstance(requirements, list)
    assert "PyYAML>=6.0,<7.0" in requirements
    assert "go2_bridge" in requirements

    package_xml = (PACKAGE_ROOTS["go2_bridge"] / "package.xml").read_text(
        encoding="utf-8"
    )
    assert "unitree_sdk2py" in package_xml
    assert "fail closed" in package_xml
    assert "<exec_depend>unitree_sdk2py</exec_depend>" not in package_xml

    bridge_requirements = _literal_setup_value("go2_bridge", "install_requires")
    assert bridge_requirements == []


def test_voice_gateway_keeps_uvicorn_launcher_without_a_fake_console_entry_point() -> (
    None
):
    setup_keywords = _setup_keywords("voice_gateway")
    assert "entry_points" not in setup_keywords
    requirements = _literal_setup_value("voice_gateway", "install_requires")
    assert isinstance(requirements, list)
    assert "uvicorn>=0.29,<1.0" in requirements
    assert "go2_bridge" in requirements


def test_ros_entrypoints_use_hardened_node_wrappers() -> None:
    assert _literal_setup_value("go2_bridge", "entry_points") == {
        "console_scripts": [
            "go2_action_state_adapter = go2_bridge.action_state_adapter_node:main",
            "go2_command_bridge = go2_bridge.command_bridge_node:main",
            "go2_telemetry_adapter = go2_bridge.telemetry_adapter_node:main",
        ]
    }
    assert _literal_setup_value("task_manager", "entry_points") == {
        "console_scripts": [
            "voice_orchestrator = task_manager.ros_orchestrator:main",
        ]
    }


def test_install_metadata_carries_launch_and_static_assets() -> None:
    bridge_keywords = _setup_keywords("go2_bridge")
    bridge_data_files = ast.literal_eval(bridge_keywords["data_files"])
    assert (
        "share/go2_bridge/launch",
        [
            "launch/go2_action_state_adapter.launch.py",
            "launch/go2_telemetry_adapter.launch.py",
        ],
    ) in bridge_data_files

    voice_keywords = _setup_keywords("voice_gateway")
    assert ast.literal_eval(voice_keywords["package_data"]) == {
        "voice_gateway": ["static/*"]
    }
