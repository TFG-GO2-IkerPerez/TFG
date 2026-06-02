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
        ]
    )
