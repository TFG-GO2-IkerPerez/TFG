from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


def _read(relative_path: str) -> str:
    return (REPO_ROOT / relative_path).read_text(encoding="utf-8")


def test_runtime_and_smokes_do_not_depend_on_ros2_daemon() -> None:
    scripts = (
        "scripts/run_voice_nav2_demo.sh",
        "scripts/smoke_voice_nav2_motion.sh",
        "scripts/smoke_voice_nav2_contract.sh",
        "scripts/smoke_voice_nav2_stress.sh",
        "scripts/smoke_nav2_safety_layers.sh",
        "scripts/doctor_gazebo_factory_service.sh",
    )

    for script in scripts:
        content = _read(script)
        assert "export ROS2CLI_NO_DAEMON=1" in content, script
        assert "ros2 daemon start" not in content, script
        assert "ros2 daemon stop >/dev/null" not in content, script


def test_stop_script_bounds_ros2_daemon_cleanup() -> None:
    content = _read("scripts/stop_voice_nav2_demo.sh")

    assert "timeout --kill-after=1s 5 ros2 daemon stop" in content


def test_desktop_ros_status_uses_direct_cli() -> None:
    content = _read("scripts/install_v2_visualizacion_desktop.sh")

    assert "export ROS2CLI_NO_DAEMON=1" in content
    assert "ros2 daemon start" not in content
