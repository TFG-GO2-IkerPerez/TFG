"""Contract for the simulation-only front RGB evidence camera.

The orbital RGB-D camera remains the primary perception source.  This camera
exists solely to provide a truthful Go2-perspective snapshot in Gazebo.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GO2_MODEL = ROOT / "ros2_ws/src/bringup/robot_bringup/models/tfg_go2/model.sdf"


def _sensor(root: ET.Element, name: str) -> ET.Element:
    sensor = root.find(f".//sensor[@name='{name}']")
    assert sensor is not None, f"missing {name} sensor"
    return sensor


def test_go2_model_keeps_depth_sensor_and_point_cloud_contract() -> None:
    root = ET.parse(GO2_MODEL).getroot()
    depth = _sensor(root, "intel_realsense_r200_depth")

    assert depth.get("type") == "depth"
    plugin = depth.find("plugin[@name='intel_realsense_r200_depth_driver']")
    assert plugin is not None
    assert plugin.get("filename") == "libgazebo_ros_camera.so"
    assert plugin.findtext("camera_name") == "intel_realsense_r200_depth"
    assert plugin.findtext("frame_name") == "camera_optical_frame"


def test_go2_front_rgb_camera_has_a_stable_non_colliding_topic_contract() -> None:
    root = ET.parse(GO2_MODEL).getroot()
    front = _sensor(root, "go2_front_rgb")

    assert front.get("type") == "camera"
    assert front.findtext("always_on") == "1"
    assert front.findtext("update_rate") == "10"
    assert front.findtext("visualize") == "false"
    camera = front.find("camera[@name='go2_front']")
    assert camera is not None
    assert camera.findtext("image/width") == "640"
    assert camera.findtext("image/height") == "360"
    assert camera.findtext("image/format") == "R8G8B8"
    assert camera.findtext("clip/near") == "0.08"
    assert camera.findtext("clip/far") == "20.0"

    plugin = front.find("plugin[@name='go2_front_rgb_driver']")
    assert plugin is not None
    assert plugin.get("filename") == "libgazebo_ros_camera.so"
    assert plugin.findtext("ros/namespace") == "/tfg/sim"
    assert plugin.findtext("camera_name") == "go2_front"
    assert plugin.findtext("frame_name") == "camera_optical_frame"

    stable_image_topic = "/tfg/sim/go2_front/image_raw"
    stable_info_topic = "/tfg/sim/go2_front/camera_info"
    depth_prefix = "/intel_realsense_r200_depth"
    assert stable_image_topic.startswith("/tfg/sim/go2_front/")
    assert stable_info_topic.startswith("/tfg/sim/go2_front/")
    assert not stable_image_topic.startswith(depth_prefix)
    assert not stable_info_topic.startswith(depth_prefix)
