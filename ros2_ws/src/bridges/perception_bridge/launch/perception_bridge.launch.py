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
    model = LaunchConfiguration("model")
    weights_path = LaunchConfiguration("weights_path")
    device = LaunchConfiguration("device")
    image_topic = LaunchConfiguration("image_topic")
    depth_topic = LaunchConfiguration("depth_topic")
    camera_info_topic = LaunchConfiguration("camera_info_topic")
    camera_frame = LaunchConfiguration("camera_frame")
    scan_topic = LaunchConfiguration("scan_topic")
    target_frame = LaunchConfiguration("target_frame")
    base_frame = LaunchConfiguration("base_frame")
    robot_pose_health_topic = LaunchConfiguration("robot_pose_health_topic")
    robot_pose_max_health_age_s = LaunchConfiguration("robot_pose_max_health_age_s")
    robot_pose_require_health = LaunchConfiguration("robot_pose_require_health")
    camera_source_mode = LaunchConfiguration("camera_source_mode")
    camera_alias = LaunchConfiguration("camera_alias")
    camera_map_revision = LaunchConfiguration("camera_map_revision")
    calibration_manifest = LaunchConfiguration("calibration_manifest")
    depth_aligned_to_color = LaunchConfiguration("depth_aligned_to_color")
    lidar_enabled = LaunchConfiguration("lidar_enabled")
    lidar_calibration_validated = LaunchConfiguration("lidar_calibration_validated")
    lidar_camera_to_scan_yaw_deg = LaunchConfiguration("lidar_camera_to_scan_yaw_deg")
    node_name = LaunchConfiguration("node_name")
    inventory_output_topic = LaunchConfiguration("inventory_output_topic")
    health_output_topic = LaunchConfiguration("health_output_topic")
    annotated_output_topic = LaunchConfiguration("annotated_output_topic")
    annotated_enabled = LaunchConfiguration("annotated_enabled")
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
            DeclareLaunchArgument(
                "model",
                description="Identidad de modelo obligatoria; no se infiere del YAML.",
            ),
            DeclareLaunchArgument(
                "weights_path",
                description="Ruta local obligatoria a los pesos ya preparados.",
            ),
            DeclareLaunchArgument(
                "device",
                description="Dispositivo de inferencia explicito, por ejemplo 0 o cpu.",
            ),
            DeclareLaunchArgument(
                "image_topic", default_value="/tfg/orbital/color/image_raw"
            ),
            DeclareLaunchArgument(
                "depth_topic",
                default_value="/tfg/orbital/aligned_depth_to_color/image_raw",
            ),
            DeclareLaunchArgument(
                "camera_info_topic",
                default_value="/tfg/orbital/color/camera_info",
            ),
            DeclareLaunchArgument(
                "camera_frame", default_value="orbital_color_optical_frame"
            ),
            DeclareLaunchArgument("scan_topic", default_value="/scan"),
            DeclareLaunchArgument("target_frame", default_value="map"),
            DeclareLaunchArgument("base_frame", default_value="base_link"),
            DeclareLaunchArgument("robot_pose_health_topic", default_value=""),
            DeclareLaunchArgument("robot_pose_max_health_age_s", default_value="1.0"),
            DeclareLaunchArgument("robot_pose_require_health", default_value="false"),
            DeclareLaunchArgument(
                "camera_source_mode", default_value="external_rgbd_map"
            ),
            DeclareLaunchArgument(
                "camera_alias", default_value="primary_orbital_camera"
            ),
            DeclareLaunchArgument("camera_map_revision", default_value="UNSET"),
            DeclareLaunchArgument(
                "calibration_manifest",
                default_value="",
                description=(
                    "Manifiesto privado de calibracion orbital. Vacio mantiene "
                    "la percepcion en 2D sin goals."
                ),
            ),
            DeclareLaunchArgument("depth_aligned_to_color", default_value="true"),
            DeclareLaunchArgument("lidar_enabled", default_value="false"),
            DeclareLaunchArgument("lidar_calibration_validated", default_value="false"),
            DeclareLaunchArgument("lidar_camera_to_scan_yaw_deg", default_value="0.0"),
            DeclareLaunchArgument("node_name", default_value="perception_bridge"),
            DeclareLaunchArgument(
                "inventory_output_topic",
                default_value="/tfg/perception/detections",
                description=(
                    "Permite aislar observadores diagnosticos sin sustituir el "
                    "inventario geometrico canonico."
                ),
            ),
            DeclareLaunchArgument(
                "health_output_topic",
                default_value="/tfg/perception/health",
                description=(
                    "Topic de salud del proceso. Los perfiles diagnosticos deben "
                    "usar un topic separado del health autoritativo."
                ),
            ),
            DeclareLaunchArgument(
                "annotated_output_topic",
                default_value="/tfg/perception/annotated",
                description=(
                    "Imagen de observabilidad con cajas 2D. No transporta "
                    "coordenadas navegables ni autoridad de movimiento."
                ),
            ),
            DeclareLaunchArgument("annotated_enabled", default_value="true"),
            Node(
                package="perception_bridge",
                executable="yolo26_perception_node",
                name=node_name,
                output="screen",
                remappings=[
                    ("/tfg/perception/detections", inventory_output_topic),
                    ("/tfg/perception/health", health_output_topic),
                    ("/tfg/perception/annotated", annotated_output_topic),
                ],
                parameters=[
                    config,
                    {
                        "deployment_profile": profile,
                        "backend": backend,
                        "yolo26.model": model,
                        "yolo26.weights_path": weights_path,
                        "yolo26.device": ParameterValue(device, value_type=str),
                        "topics.image": image_topic,
                        "topics.depth": depth_topic,
                        "topics.camera_info": camera_info_topic,
                        "frames.camera": camera_frame,
                        "topics.scan": scan_topic,
                        "frames.target": target_frame,
                        "frames.base": base_frame,
                        "robot_pose.health_topic": robot_pose_health_topic,
                        "robot_pose.max_health_age_s": ParameterValue(
                            robot_pose_max_health_age_s, value_type=float
                        ),
                        "robot_pose.require_health": ParameterValue(
                            robot_pose_require_health, value_type=bool
                        ),
                        "camera.source_mode": camera_source_mode,
                        "camera.alias": camera_alias,
                        "camera.map_revision": camera_map_revision,
                        "camera.calibration_manifest": calibration_manifest,
                        "depth_aligned_to_color": ParameterValue(
                            depth_aligned_to_color, value_type=bool
                        ),
                        "lidar.enabled": ParameterValue(lidar_enabled, value_type=bool),
                        "lidar.calibration_validated": ParameterValue(
                            lidar_calibration_validated, value_type=bool
                        ),
                        "lidar.camera_to_scan_yaw_deg": ParameterValue(
                            lidar_camera_to_scan_yaw_deg, value_type=float
                        ),
                        "visualization.annotated_enabled": ParameterValue(
                            annotated_enabled, value_type=bool
                        ),
                    },
                ],
            ),
        ]
    )
