from __future__ import annotations

import argparse
import json
from copy import deepcopy

try:
    import rclpy
    from go2_d1_interfaces.msg import (
        ExecutionResult,
        HighLevelCommand as HighLevelCommandMsg,
    )
    from go2_d1_interfaces.srv import SubmitHighLevelCommand
    from rclpy.node import Node
    from std_msgs.msg import String
except ImportError as exc:  # pragma: no cover - exercised in ROS env only
    rclpy = None
    Node = object  # type: ignore[assignment]
    _ROS_IMPORT_ERROR = exc
else:
    _ROS_IMPORT_ERROR = None


def _require_ros() -> None:
    if rclpy is None:
        raise RuntimeError(
            "rclpy y go2_d1_interfaces son obligatorios para ejecutar los mocks ROS."
        ) from _ROS_IMPORT_ERROR


def _safe_loads(payload: str) -> dict[str, object]:
    if not payload:
        return {}
    try:
        value = json.loads(payload)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _publish_json(publisher, payload: dict[str, object]) -> None:
    publisher.publish(
        String(data=json.dumps(payload, ensure_ascii=False, sort_keys=True))
    )


class MockGo2BridgeNode(Node):  # pragma: no cover - integration-tested in Docker
    def __init__(self) -> None:
        super().__init__("mock_go2_bridge")
        self.state = {
            "x_m": 0.0,
            "y_m": 0.0,
            "heading_deg": 0.0,
            "moving": False,
            "last_nav_goal": None,
            "near_marker_id": None,
        }
        self.publisher = self.create_publisher(String, "/mock/go2_bridge/state", 10)
        self.create_subscription(
            HighLevelCommandMsg,
            "/hri/high_level_command",
            self._handle_command,
            10,
        )

    def _handle_command(self, msg: HighLevelCommandMsg) -> None:
        parameters = _safe_loads(msg.parameters_json)
        if msg.action == "move_forward":
            self.state["x_m"] += float(parameters.get("distance_m", 0.0))
            self.state["moving"] = True
        elif msg.action == "move_backward":
            self.state["x_m"] -= float(parameters.get("distance_m", 0.0))
            self.state["moving"] = True
        elif msg.action == "turn_left":
            self.state["heading_deg"] += float(parameters.get("degrees", 0.0))
            self.state["moving"] = True
        elif msg.action == "turn_right":
            self.state["heading_deg"] -= float(parameters.get("degrees", 0.0))
            self.state["moving"] = True
        elif msg.action == "go_to_pose":
            goal = {
                "x_m": float(parameters.get("x_m", 0.0)),
                "y_m": float(parameters.get("y_m", 0.0)),
                "yaw_deg": float(parameters.get("yaw_deg", 0.0)),
            }
            self.state["x_m"] = goal["x_m"]
            self.state["y_m"] = goal["y_m"]
            self.state["heading_deg"] = goal["yaw_deg"]
            self.state["moving"] = False
            self.state["last_nav_goal"] = goal
        elif msg.action == "return_home":
            self.state["x_m"] = 0.0
            self.state["y_m"] = 0.0
            self.state["heading_deg"] = 0.0
            self.state["moving"] = False
            self.state["last_nav_goal"] = {"x_m": 0.0, "y_m": 0.0, "yaw_deg": 0.0}
        elif msg.action == "approach_marker":
            self.state["near_marker_id"] = parameters.get("marker_id")
            self.state["moving"] = False
        elif msg.action in ("stop", "inspect", "inspect_marker"):
            self.state["moving"] = False

        _publish_json(
            self.publisher,
            {"action": msg.action, "target": msg.target, "state": deepcopy(self.state)},
        )


class MockD1BridgeNode(Node):  # pragma: no cover - integration-tested in Docker
    def __init__(self) -> None:
        super().__init__("mock_d1_bridge")
        self.state = {"pose": "stowed", "gripper_open": True}
        self.publisher = self.create_publisher(String, "/mock/d1_bridge/state", 10)
        self.create_subscription(
            HighLevelCommandMsg,
            "/hri/high_level_command",
            self._handle_command,
            10,
        )

    def _handle_command(self, msg: HighLevelCommandMsg) -> None:
        if msg.action == "arm_ready":
            self.state["pose"] = "ready"
        elif msg.action == "arm_stow":
            self.state["pose"] = "stowed"
        elif msg.action == "gripper_open":
            self.state["gripper_open"] = True
        elif msg.action == "gripper_close":
            self.state["gripper_open"] = False
        elif msg.action == "inspect":
            self.state["pose"] = "inspection"
        elif msg.action == "inspect_marker":
            self.state["pose"] = "inspection"

        _publish_json(
            self.publisher,
            {"action": msg.action, "target": msg.target, "state": deepcopy(self.state)},
        )


class MockRobotStateNode(Node):  # pragma: no cover - integration-tested in Docker
    def __init__(self) -> None:
        super().__init__("mock_robot_state")
        self.publisher = self.create_publisher(String, "/mock/robot_state", 10)
        self.create_subscription(String, "/hri/state_snapshot", self._handle_state, 10)

    def _handle_state(self, msg: String) -> None:
        payload = _safe_loads(msg.data)
        _publish_json(
            self.publisher,
            {"source_topic": "/hri/state_snapshot", "state": payload},
        )


class MockExecutionFeedbackNode(
    Node
):  # pragma: no cover - integration-tested in Docker
    def __init__(self) -> None:
        super().__init__("mock_execution_feedback")
        self.publisher = self.create_publisher(String, "/mock/execution_feedback", 10)
        self.create_subscription(
            ExecutionResult,
            "/hri/execution_result",
            self._handle_result,
            10,
        )

    def _handle_result(self, msg: ExecutionResult) -> None:
        _publish_json(
            self.publisher,
            {
                "accepted": msg.accepted,
                "executed": msg.executed,
                "requires_confirmation": msg.requires_confirmation,
                "safety_level": msg.safety_level,
                "reason": msg.reason,
                "state_before": msg.state_before,
                "state_after": msg.state_after,
                "execution_json": _safe_loads(msg.execution_json),
            },
        )


def _spin_node(node_type) -> None:
    _require_ros()
    rclpy.init()
    node = node_type()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


def mock_go2_bridge_main() -> None:
    _spin_node(MockGo2BridgeNode)


def mock_d1_bridge_main() -> None:
    _spin_node(MockD1BridgeNode)


def mock_robot_state_main() -> None:
    _spin_node(MockRobotStateNode)


def mock_execution_feedback_main() -> None:
    _spin_node(MockExecutionFeedbackNode)


def mock_hri_input_main() -> None:  # pragma: no cover - integration-tested in Docker
    _require_ros()
    parser = argparse.ArgumentParser(description="Cliente manual para el mock HRI.")
    parser.add_argument("text", help="Comando de alto nivel a enviar.")
    parser.add_argument("--source", default="mock_hri_input")
    parser.add_argument("--auto-confirm", action="store_true")
    parser.add_argument(
        "--confirmation-count",
        type=int,
        default=None,
        help="Numero explicito de confirmaciones humanas aportadas.",
    )
    parser.add_argument(
        "--service-name",
        default="/hri/submit_high_level_command",
        help="Nombre del servicio ROS 2 a invocar.",
    )
    args = parser.parse_args()

    init_here = not rclpy.ok()
    if init_here:
        rclpy.init()

    node = rclpy.create_node("mock_hri_input_client")
    try:
        client = node.create_client(SubmitHighLevelCommand, args.service_name)
        if not client.wait_for_service(timeout_sec=3.0):
            raise RuntimeError(f"El servicio {args.service_name} no esta disponible.")

        request = SubmitHighLevelCommand.Request()
        request.text = args.text
        request.source = args.source
        request.auto_confirm = bool(args.auto_confirm)
        request.confirmation_count = (
            max(0, int(args.confirmation_count))
            if args.confirmation_count is not None
            else (1 if args.auto_confirm else 0)
        )

        future = client.call_async(request)
        rclpy.spin_until_future_complete(node, future, timeout_sec=10.0)
        if not future.done() or future.result() is None:
            raise RuntimeError(f"La llamada a {args.service_name} expiro.")

        response = future.result()
        print(
            json.dumps(
                {
                    "accepted": response.accepted,
                    "executed": response.executed,
                    "requires_confirmation": response.requires_confirmation,
                    "required_confirmations": response.required_confirmations,
                    "confirmations_provided": response.confirmations_provided,
                    "action": response.action,
                    "target": response.target,
                    "normalized_text": response.normalized_text,
                    "parameters_json": _safe_loads(response.parameters_json),
                    "message": response.message,
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
        )
    finally:
        node.destroy_node()
        if init_here and rclpy.ok():
            rclpy.shutdown()
