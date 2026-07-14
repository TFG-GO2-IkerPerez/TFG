from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare


def generate_launch_description() -> LaunchDescription:
    config = LaunchConfiguration("config")
    profile = LaunchConfiguration("deployment_profile")
    backend = LaunchConfiguration("backend")
    weights_path = LaunchConfiguration("weights_path")
    device = LaunchConfiguration("device")
    image_topic = LaunchConfiguration("image_topic")
    depth_topic = LaunchConfiguration("depth_topic")
    camera_info_topic = LaunchConfiguration("camera_info_topic")
    scan_topic = LaunchConfiguration("scan_topic")
    lidar_enabled = LaunchConfiguration("lidar_enabled")
    lidar_calibration_validated = LaunchConfiguration("lidar_calibration_validated")
    lidar_camera_to_scan_yaw_deg = LaunchConfiguration("lidar_camera_to_scan_yaw_deg")
    return LaunchDescription(
        [
            DeclareLaunchArgument(
                "config",
                default_value=PathJoinSubstitution(
                    [FindPackageShare("perception_bridge"), "config", "yolo26.yaml"]
                ),
            ),
            DeclareLaunchArgument(
                "deployment_profile", default_value="HARDWARE_SAFE_LAB"
            ),
            DeclareLaunchArgument("backend", default_value="yolo26"),
            DeclareLaunchArgument("weights_path", default_value=""),
            DeclareLaunchArgument("device", default_value="cpu"),
            DeclareLaunchArgument(
                "image_topic", default_value="/go2/front_camera/image_raw"
            ),
            DeclareLaunchArgument(
                "depth_topic",
                default_value="/tfg/perception/unconfigured/depth",
            ),
            DeclareLaunchArgument(
                "camera_info_topic",
                default_value="/tfg/perception/unconfigured/camera_info",
            ),
            DeclareLaunchArgument("scan_topic", default_value="/scan"),
            DeclareLaunchArgument("lidar_enabled", default_value="false"),
            DeclareLaunchArgument("lidar_calibration_validated", default_value="false"),
            DeclareLaunchArgument("lidar_camera_to_scan_yaw_deg", default_value="0.0"),
            Node(
                package="perception_bridge",
                executable="yolo26_perception_node",
                name="perception_bridge",
                output="screen",
                parameters=[
                    config,
                    {
                        "deployment_profile": profile,
                        "backend": backend,
                        "yolo26.weights_path": weights_path,
                        "yolo26.device": device,
                        "topics.image": image_topic,
                        "topics.depth": depth_topic,
                        "topics.camera_info": camera_info_topic,
                        "topics.scan": scan_topic,
                        "lidar.enabled": ParameterValue(lidar_enabled, value_type=bool),
                        "lidar.calibration_validated": ParameterValue(
                            lidar_calibration_validated, value_type=bool
                        ),
                        "lidar.camera_to_scan_yaw_deg": ParameterValue(
                            lidar_camera_to_scan_yaw_deg, value_type=float
                        ),
                    },
                ],
            ),
        ]
    )
