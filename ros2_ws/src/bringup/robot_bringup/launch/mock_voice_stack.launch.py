from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description() -> LaunchDescription:
    command_log_path = LaunchConfiguration("command_log_path")
    return LaunchDescription(
        [
            DeclareLaunchArgument(
                "command_log_path",
                default_value="/workspace/var/mock_hw/command_log.jsonl",
                description="Ruta del log JSONL del runtime mock.",
            ),
            Node(
                package="task_manager",
                executable="voice_orchestrator",
                name="voice_orchestrator",
                output="screen",
                parameters=[
                    {
                        "command_log_path": command_log_path,
                    }
                ],
            ),
            Node(
                package="mock_hw",
                executable="mock_go2_bridge",
                name="mock_go2_bridge",
                output="screen",
            ),
            Node(
                package="mock_hw",
                executable="mock_d1_bridge",
                name="mock_d1_bridge",
                output="screen",
            ),
            Node(
                package="mock_hw",
                executable="mock_robot_state",
                name="mock_robot_state",
                output="screen",
            ),
            Node(
                package="mock_hw",
                executable="mock_execution_feedback",
                name="mock_execution_feedback",
                output="screen",
            ),
        ]
    )
