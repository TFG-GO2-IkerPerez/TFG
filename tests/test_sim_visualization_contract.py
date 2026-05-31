from __future__ import annotations

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
RVIZ_PROFILES = (
    REPO_ROOT / "config/rviz/voice_nav2_sim_demo.rviz",
    REPO_ROOT / "config/rviz/voice_nav2_sim_demo_software.rviz",
)
HRI_LAUNCH = (
    REPO_ROOT
    / "ros2_ws/src/bringup/robot_bringup/launch/voice_nav2_sim_demo.launch.py"
)


def test_sim_rviz_camera_displays_use_humble_topic_property() -> None:
    expected_topics = (
        "/tfg/sim_demo/front_camera/image_raw",
        "/tfg/sim_demo/external_camera/image_raw",
    )
    for profile in RVIZ_PROFILES:
        content = profile.read_text(encoding="utf-8")
        assert "Image Topic:" not in content, profile
        assert content.count("Class: rviz_default_plugins/Image") == 2, profile
        for topic in expected_topics:
            assert f"Value: {topic}" in content, (profile, topic)


def test_hri_launch_propagates_simulation_clock_to_both_nodes() -> None:
    content = HRI_LAUNCH.read_text(encoding="utf-8")
    assert 'DeclareLaunchArgument(\n                "use_sim_time"' in content
    assert content.count('"use_sim_time": use_sim_time') == 2
