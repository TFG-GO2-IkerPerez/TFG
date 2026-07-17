"""Launch the non-actuating authenticated Go2 action-state projection."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description() -> LaunchDescription:
    arguments = [
        DeclareLaunchArgument(
            "command_topic", default_value="/tfg/go2/high_level_command"
        ),
        DeclareLaunchArgument(
            "bridge_status_topic", default_value="/tfg/go2/command_bridge/status"
        ),
        DeclareLaunchArgument(
            "action_state_topic", default_value="/tfg/hri/action_state"
        ),
        DeclareLaunchArgument("target_mode", default_value="HARDWARE_SAFE_LAB"),
        DeclareLaunchArgument("terminal_max_age_s", default_value="30.0"),
        DeclareLaunchArgument("terminal_future_skew_s", default_value="5.0"),
        DeclareLaunchArgument("max_correlations", default_value="256"),
    ]

    adapter = Node(
        package="go2_bridge",
        executable="go2_action_state_adapter",
        name="go2_action_state_adapter",
        output="screen",
        parameters=[
            {
                "command_topic": LaunchConfiguration("command_topic"),
                "bridge_status_topic": LaunchConfiguration("bridge_status_topic"),
                "action_state_topic": LaunchConfiguration("action_state_topic"),
                "target_mode": LaunchConfiguration("target_mode"),
                "terminal_max_age_s": ParameterValue(
                    LaunchConfiguration("terminal_max_age_s"), value_type=float
                ),
                "terminal_future_skew_s": ParameterValue(
                    LaunchConfiguration("terminal_future_skew_s"), value_type=float
                ),
                "max_correlations": ParameterValue(
                    LaunchConfiguration("max_correlations"), value_type=int
                ),
            }
        ],
    )

    return LaunchDescription([*arguments, adapter])
