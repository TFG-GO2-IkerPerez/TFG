from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


def generate_launch_description() -> LaunchDescription:
    config = LaunchConfiguration("config")
    profile = LaunchConfiguration("deployment_profile")
    backend = LaunchConfiguration("backend")
    weights_path = LaunchConfiguration("weights_path")
    image_topic = LaunchConfiguration("image_topic")
    depth_topic = LaunchConfiguration("depth_topic")
    camera_info_topic = LaunchConfiguration("camera_info_topic")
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
            DeclareLaunchArgument("image_topic", default_value="/frontvideostream"),
            DeclareLaunchArgument(
                "depth_topic", default_value="/camera/depth/image_rect_raw"
            ),
            DeclareLaunchArgument(
                "camera_info_topic", default_value="/camera/color/camera_info"
            ),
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
                        "topics.image": image_topic,
                        "topics.depth": depth_topic,
                        "topics.camera_info": camera_info_topic,
                    },
                ],
            ),
        ]
    )
