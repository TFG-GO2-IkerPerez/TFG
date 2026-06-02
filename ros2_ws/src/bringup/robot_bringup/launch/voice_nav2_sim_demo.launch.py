from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description() -> LaunchDescription:
    command_log_path = LaunchConfiguration("command_log_path")
    scenario = LaunchConfiguration("scenario")
    use_sim_time = LaunchConfiguration("use_sim_time")
    return LaunchDescription(
        [
            DeclareLaunchArgument(
                "command_log_path",
                default_value="/tmp/tfg_voice_nav2_command_log.jsonl",
                description="Ruta del log JSONL del runtime HRI.",
            ),
            DeclareLaunchArgument(
                "scenario",
                default_value="lab_semantic",
                description="Escenario visual HRI seleccionado para RViz.",
            ),
            DeclareLaunchArgument(
                "use_sim_time",
                default_value="true",
                description="Usa el reloj publicado por Gazebo para alinear TF y telemetria.",
            ),
            Node(
                package="task_manager",
                executable="voice_orchestrator",
                name="voice_orchestrator",
                output="screen",
                parameters=[
                    {
                        "command_log_path": command_log_path,
                        "use_sim_time": use_sim_time,
                    }
                ],
            ),
            Node(
                package="mock_hw",
                executable="turtlebot_hri_adapter",
                name="turtlebot_hri_adapter",
                output="screen",
                parameters=[{"scenario": scenario, "use_sim_time": use_sim_time}],
            ),
        ]
    )
