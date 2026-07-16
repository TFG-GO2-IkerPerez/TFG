from __future__ import annotations

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
BRIDGE_ROOT = REPO_ROOT / "ros2_ws" / "src" / "bridges" / "go2_video_bridge"


def test_front_video_relay_is_bounded_and_publishes_images_without_inventing_calibration() -> (
    None
):
    source = (BRIDGE_ROOT / "src" / "go2_front_video_relay.cpp").read_text(
        encoding="utf-8"
    )
    cmake = (BRIDGE_ROOT / "CMakeLists.txt").read_text(encoding="utf-8")
    package = (BRIDGE_ROOT / "package.xml").read_text(encoding="utf-8")

    assert '"image_topic", "/go2/front_camera/image_raw"' in source
    assert '"frame_id", ""' in source
    assert '"health_topic", "/go2/front_camera/health"' in source
    assert "SensorDataQoS" in source
    assert "read_jpeg_dimensions" in source
    assert "max_payload_bytes" in source
    assert "max_frame_pixels" in source
    assert "payload.size() > max_payload_bytes_" in source
    assert "watchdog_timeout_ms" in source
    assert "host_relay_receive_time_no_camera_capture_timestamp" in source
    assert "StaticTransformBroadcaster" not in source
    assert "sendTransform" not in source
    assert "CameraInfo" not in source
    assert "tf2_ros" not in cmake
    assert "geometry_msgs" not in cmake
    assert "tf2_ros" not in package
    assert "geometry_msgs" not in package
    assert "find_package(OpenCV REQUIRED)" in cmake
    assert "find_package(std_msgs REQUIRED)" in cmake
    assert "<depend>opencv</depend>" in package
    assert "<depend>std_msgs</depend>" in package


def test_direct_camera_bridge_is_bounded_and_does_not_compete_with_relay() -> None:
    source = (REPO_ROOT / "tools" / "go2_front_camera_bridge.py").read_text(
        encoding="utf-8"
    )

    assert 'DIRECT_IMAGE_TOPIC = "/go2/front_camera/image_direct"' in source
    assert "CANONICAL_VIDEO_ROUTE" in source
    assert "read_jpeg_dimensions" in source
    assert "max_payload_bytes" in source
    assert "samples: queue.Queue[object] = queue.Queue(maxsize=1)" in source
    assert "samples.get(timeout=wait_timeout)" in source
    assert "dds_max_reconnects" in source
    assert "watchdog DDS agotado; se reconecta el subscriber" in source
    assert "host_relay_receive_time_no_camera_capture_timestamp" in source
    assert "ReliabilityPolicy.BEST_EFFORT" in source


def test_primary_orbital_perception_is_2d_and_calibration_fail_closed() -> None:
    launch = (
        REPO_ROOT
        / "ros2_ws/src/bridges/perception_bridge/launch/perception_bridge.launch.py"
    ).read_text(encoding="utf-8")
    configs = [
        REPO_ROOT / "config/perception/yolo26.yaml",
        REPO_ROOT / "ros2_ws/src/bridges/perception_bridge/config/yolo26.yaml",
    ]

    assert 'default_value="/tfg/orbital/color/image_raw"' in launch
    assert 'default_value="/tfg/orbital/aligned_depth_to_color/image_raw"' in launch
    assert 'default_value="/tfg/orbital/color/camera_info"' in launch
    assert '"camera_source_mode", default_value="external_rgbd_map"' in launch
    for config_path in configs:
        config = config_path.read_text(encoding="utf-8")
        assert "image: /tfg/orbital/color/image_raw" in config
        assert "depth: /tfg/orbital/aligned_depth_to_color/image_raw" in config
        assert "camera_info: /tfg/orbital/color/camera_info" in config
        assert "target: map" in config
        assert "base: base_link" in config
        assert "source_mode: external_rgbd_map" in config
        assert 'calibration_manifest: ""' in config
        assert "depth_aligned_to_color: true" in config
        assert "calibration_validated: false" in config
