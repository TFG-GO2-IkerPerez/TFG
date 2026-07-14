"""Launch the read-only Unitree telemetry normalization path."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def _float_parameter(name: str) -> ParameterValue:
    return ParameterValue(LaunchConfiguration(name), value_type=float)


def generate_launch_description() -> LaunchDescription:
    arguments = [
        DeclareLaunchArgument("low_state_topic", default_value="/lowstate"),
        DeclareLaunchArgument(
            "sport_mode_state_topic", default_value="/sportmodestate"
        ),
        DeclareLaunchArgument("odom_source_topic", default_value="/utlidar/robot_odom"),
        DeclareLaunchArgument("cloud_source_topic", default_value="/utlidar/cloud"),
        DeclareLaunchArgument("health_topic", default_value="/tfg/go2/health"),
        DeclareLaunchArgument(
            "motion_mode_topic", default_value="/tfg/go2/motion_mode"
        ),
        DeclareLaunchArgument("odom_topic", default_value="/tfg/go2/odom"),
        DeclareLaunchArgument("cloud_topic", default_value="/tfg/go2/cloud"),
        DeclareLaunchArgument("scan_topic", default_value="/tfg/go2/safety_scan"),
        DeclareLaunchArgument(
            "telemetry_status_topic", default_value="/tfg/go2/telemetry_status"
        ),
        DeclareLaunchArgument("odom_max_age_s", default_value="0.5"),
        DeclareLaunchArgument("cloud_max_age_s", default_value="1.0"),
        DeclareLaunchArgument("low_state_max_age_s", default_value="1.0"),
        DeclareLaunchArgument("sport_mode_max_age_s", default_value="2.0"),
        DeclareLaunchArgument("status_period_s", default_value="0.5"),
        DeclareLaunchArgument("target_frame", default_value=""),
        DeclareLaunchArgument("min_height", default_value="-0.30"),
        DeclareLaunchArgument("max_height", default_value="0.30"),
        DeclareLaunchArgument("range_min", default_value="0.20"),
        DeclareLaunchArgument("range_max", default_value="8.0"),
    ]

    telemetry_adapter = Node(
        package="go2_bridge",
        executable="go2_telemetry_adapter",
        name="go2_telemetry_adapter",
        output="screen",
        parameters=[
            {
                "low_state_topic": LaunchConfiguration("low_state_topic"),
                "sport_mode_state_topic": LaunchConfiguration("sport_mode_state_topic"),
                "odom_source_topic": LaunchConfiguration("odom_source_topic"),
                "cloud_source_topic": LaunchConfiguration("cloud_source_topic"),
                "health_topic": LaunchConfiguration("health_topic"),
                "motion_mode_topic": LaunchConfiguration("motion_mode_topic"),
                "odom_topic": LaunchConfiguration("odom_topic"),
                "cloud_topic": LaunchConfiguration("cloud_topic"),
                "telemetry_status_topic": LaunchConfiguration("telemetry_status_topic"),
                "odom_max_age_s": _float_parameter("odom_max_age_s"),
                "cloud_max_age_s": _float_parameter("cloud_max_age_s"),
                "low_state_max_age_s": _float_parameter("low_state_max_age_s"),
                "sport_mode_max_age_s": _float_parameter("sport_mode_max_age_s"),
                "status_period_s": _float_parameter("status_period_s"),
            }
        ],
    )

    pointcloud_adapter = Node(
        package="pointcloud_to_laserscan",
        executable="pointcloud_to_laserscan_node",
        name="go2_pointcloud_to_laserscan",
        output="screen",
        remappings=[
            ("cloud_in", LaunchConfiguration("cloud_topic")),
            ("scan", LaunchConfiguration("scan_topic")),
        ],
        parameters=[
            {
                "target_frame": LaunchConfiguration("target_frame"),
                "transform_tolerance": 0.05,
                "min_height": _float_parameter("min_height"),
                "max_height": _float_parameter("max_height"),
                "angle_min": -3.141592653589793,
                "angle_max": 3.141592653589793,
                "angle_increment": 0.008726646259971648,
                "scan_time": 0.1,
                "range_min": _float_parameter("range_min"),
                "range_max": _float_parameter("range_max"),
                "use_inf": True,
                "inf_epsilon": 1.0,
            }
        ],
    )

    return LaunchDescription([*arguments, telemetry_adapter, pointcloud_adapter])
