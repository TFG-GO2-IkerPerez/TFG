from __future__ import annotations

import json
import math
import time
from copy import deepcopy

try:
    import rclpy
    from geometry_msgs.msg import PoseStamped, Twist
    from go2_d1_interfaces.msg import (
        ExecutionResult,
        HighLevelCommand as HighLevelCommandMsg,
    )
    from nav2_msgs.action import NavigateToPose
    from rclpy.action import ActionClient
    from rclpy.node import Node
    from std_msgs.msg import String
    from visualization_msgs.msg import Marker
except ImportError as exc:  # pragma: no cover - ROS integration only
    rclpy = None
    Node = object  # type: ignore[assignment]
    _ROS_IMPORT_ERROR = exc
else:
    _ROS_IMPORT_ERROR = None


def _safe_loads(payload: str) -> dict[str, object]:
    if not payload:
        return {}
    try:
        value = json.loads(payload)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _yaw_to_quaternion(yaw_deg: float) -> tuple[float, float, float, float]:
    yaw_rad = math.radians(yaw_deg)
    return (0.0, 0.0, math.sin(yaw_rad / 2.0), math.cos(yaw_rad / 2.0))


class TurtleBotHriAdapter(Node):  # pragma: no cover - exercised in ROS sim
    def __init__(self) -> None:
        super().__init__("turtlebot_hri_adapter")
        self.declare_parameter("cmd_vel_topic", "/cmd_vel")
        self.declare_parameter("nav_action_name", "navigate_to_pose")
        self.declare_parameter("linear_speed", 0.16)
        self.declare_parameter("angular_speed", 0.55)

        self.cmd_vel_topic = str(self.get_parameter("cmd_vel_topic").value)
        self.linear_speed = float(self.get_parameter("linear_speed").value)
        self.angular_speed = float(self.get_parameter("angular_speed").value)

        self.last_command: HighLevelCommandMsg | None = None
        self.status = {
            "mode": "ready",
            "last_action": None,
            "last_goal": None,
            "last_message": "Esperando orden HRI ejecutable.",
        }
        self.marker_goals = {
            "23": {"x_m": 1.5, "y_m": 0.4, "yaw_deg": 0.0},
            "1": {"x_m": 0.8, "y_m": 0.0, "yaw_deg": 0.0},
        }

        self.cmd_vel_pub = self.create_publisher(Twist, self.cmd_vel_topic, 10)
        self.status_pub = self.create_publisher(String, "/tfg/sim_demo/status", 10)
        self.marker_pub = self.create_publisher(Marker, "/tfg/sim_demo/markers", 10)
        self.nav_client = ActionClient(
            self, NavigateToPose, str(self.get_parameter("nav_action_name").value)
        )

        self.create_subscription(
            HighLevelCommandMsg,
            "/hri/high_level_command",
            self._handle_command,
            10,
        )
        self.create_subscription(
            ExecutionResult,
            "/hri/execution_result",
            self._handle_result,
            10,
        )
        self.create_timer(1.0, self._publish_status)
        self.create_timer(2.0, self._publish_marker)
        self.get_logger().info(
            f"TurtleBot HRI adapter listo: comandos HRI -> {self.cmd_vel_topic} / Nav2"
        )

    def _handle_command(self, msg: HighLevelCommandMsg) -> None:
        self.last_command = msg

    def _handle_result(self, msg: ExecutionResult) -> None:
        if not msg.executed:
            self.status.update(
                {
                    "mode": "blocked_or_waiting",
                    "last_message": msg.reason
                    or "Orden recibida, pero no ejecutada por seguridad.",
                }
            )
            self._publish_status()
            return
        if self.last_command is None:
            return
        self._execute(self.last_command)

    def _execute(self, command: HighLevelCommandMsg) -> None:
        parameters = _safe_loads(command.parameters_json)
        action = command.action
        self.status["last_action"] = action

        if action == "move_forward":
            self._drive(float(parameters.get("distance_m", 0.5)))
        elif action == "move_backward":
            self._drive(-float(parameters.get("distance_m", 0.5)))
        elif action == "turn_left":
            self._turn(float(parameters.get("degrees", 90.0)))
        elif action == "turn_right":
            self._turn(-float(parameters.get("degrees", 90.0)))
        elif action == "stop":
            self._stop()
            self.status["last_message"] = "Parada publicada en /cmd_vel."
        elif action == "go_to_pose":
            goal = {
                "x_m": float(parameters.get("x_m", 0.0)),
                "y_m": float(parameters.get("y_m", 0.0)),
                "yaw_deg": float(parameters.get("yaw_deg", 0.0)),
            }
            self._send_nav_goal(goal)
        elif action == "return_home":
            self._send_nav_goal({"x_m": 0.0, "y_m": 0.0, "yaw_deg": 0.0})
        elif action == "approach_marker":
            marker_id = str(parameters.get("marker_id", "23"))
            goal = deepcopy(self.marker_goals.get(marker_id, self.marker_goals["23"]))
            goal["marker_id"] = marker_id
            self._send_nav_goal(goal)
        elif action in {"inspect_marker", "take_snapshot", "status"}:
            self.status["last_message"] = (
                f"Accion {action} registrada. No requiere movimiento en TurtleBot."
            )
        else:
            self.status["last_message"] = f"Accion {action} sin adaptador sim visible."

        self._publish_status()

    def _drive(self, distance_m: float) -> None:
        speed = self.linear_speed if distance_m >= 0 else -self.linear_speed
        duration = min(abs(distance_m) / max(self.linear_speed, 0.01), 8.0)
        twist = Twist()
        twist.linear.x = speed
        self.status["mode"] = "cmd_vel"
        self.status["last_message"] = f"Publicando avance {distance_m:.2f} m en /cmd_vel."
        end_time = time.monotonic() + duration
        while time.monotonic() < end_time and rclpy.ok():
            self.cmd_vel_pub.publish(twist)
            time.sleep(0.08)
        self._stop()

    def _turn(self, degrees: float) -> None:
        speed = self.angular_speed if degrees >= 0 else -self.angular_speed
        duration = min(abs(math.radians(degrees)) / max(self.angular_speed, 0.01), 8.0)
        twist = Twist()
        twist.angular.z = speed
        self.status["mode"] = "cmd_vel"
        self.status["last_message"] = f"Publicando giro {degrees:.1f} grados en /cmd_vel."
        end_time = time.monotonic() + duration
        while time.monotonic() < end_time and rclpy.ok():
            self.cmd_vel_pub.publish(twist)
            time.sleep(0.08)
        self._stop()

    def _stop(self) -> None:
        self.cmd_vel_pub.publish(Twist())

    def _send_nav_goal(self, goal: dict[str, object]) -> None:
        pose = PoseStamped()
        pose.header.frame_id = "map"
        pose.header.stamp = self.get_clock().now().to_msg()
        pose.pose.position.x = float(goal.get("x_m", 0.0))
        pose.pose.position.y = float(goal.get("y_m", 0.0))
        qx, qy, qz, qw = _yaw_to_quaternion(float(goal.get("yaw_deg", 0.0)))
        pose.pose.orientation.x = qx
        pose.pose.orientation.y = qy
        pose.pose.orientation.z = qz
        pose.pose.orientation.w = qw

        self.status.update(
            {
                "mode": "nav2",
                "last_goal": deepcopy(goal),
                "last_message": "Enviando objetivo a Nav2 NavigateToPose.",
            }
        )
        if not self.nav_client.wait_for_server(timeout_sec=2.0):
            self.status["last_message"] = (
                "Nav2 NavigateToPose no disponible todavia; abre primero la simulacion."
            )
            self.get_logger().warn(str(self.status["last_message"]))
            return

        nav_goal = NavigateToPose.Goal()
        nav_goal.pose = pose
        self.nav_client.send_goal_async(nav_goal)

    def _publish_status(self) -> None:
        self.status_pub.publish(String(data=json.dumps(self.status, sort_keys=True)))

    def _publish_marker(self) -> None:
        marker = Marker()
        marker.header.frame_id = "map"
        marker.header.stamp = self.get_clock().now().to_msg()
        marker.ns = "tfg_demo"
        marker.id = 23
        marker.type = Marker.CUBE
        marker.action = Marker.ADD
        marker.pose.position.x = 1.5
        marker.pose.position.y = 0.4
        marker.pose.position.z = 0.15
        marker.pose.orientation.w = 1.0
        marker.scale.x = 0.25
        marker.scale.y = 0.25
        marker.scale.z = 0.3
        marker.color.r = 0.05
        marker.color.g = 0.75
        marker.color.b = 1.0
        marker.color.a = 0.9
        self.marker_pub.publish(marker)


def main() -> None:  # pragma: no cover - ROS integration only
    if rclpy is None:
        raise RuntimeError("rclpy/nav2_msgs son obligatorios.") from _ROS_IMPORT_ERROR
    rclpy.init()
    node = TurtleBotHriAdapter()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
