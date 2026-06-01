from __future__ import annotations

import json
import time

try:
    from geometry_msgs.msg import Twist
    import rclpy
    from go2_d1_interfaces.srv import SubmitHighLevelCommand
except ImportError as exc:  # pragma: no cover - exercised only in ROS-capable envs
    rclpy = None
    _ROS_IMPORT_ERROR = exc
else:
    _ROS_IMPORT_ERROR = None


class RosOrchestratorClient:
    def __init__(self, service_name: str, *, language: str) -> None:
        self.service_name = service_name
        self.language = language

    def submit_text_command(
        self,
        *,
        text: str,
        source: str,
        auto_confirm: bool,
        confirmation_count: int | None = None,
    ) -> dict[str, object]:
        if rclpy is None:
            raise RuntimeError(
                "ROS mode requested but rclpy/go2_d1_interfaces are not available in this environment."
            ) from _ROS_IMPORT_ERROR

        init_here = not rclpy.ok()
        if init_here:
            rclpy.init()

        node = rclpy.create_node("voice_gateway_service_client")
        try:
            client = node.create_client(SubmitHighLevelCommand, self.service_name)
            if not client.wait_for_service(timeout_sec=3.0):
                raise RuntimeError(f"ROS service {self.service_name} is not available.")

            request = SubmitHighLevelCommand.Request()
            request.text = text
            request.source = source
            request.auto_confirm = auto_confirm
            request.confirmation_count = (
                max(0, int(confirmation_count))
                if confirmation_count is not None
                else (1 if auto_confirm else 0)
            )

            future = client.call_async(request)
            rclpy.spin_until_future_complete(node, future, timeout_sec=10.0)
            if not future.done() or future.result() is None:
                raise RuntimeError(
                    f"ROS service call to {self.service_name} timed out."
                )

            response = future.result()
            parameters = (
                json.loads(response.parameters_json) if response.parameters_json else {}
            )
            return {
                "transcription": {
                    "backend": "text",
                    "transcript": text,
                    "language": self.language,
                },
                "command": {
                    "raw_text": text,
                    "normalized_text": response.normalized_text,
                    "action": response.action,
                    "target": response.target,
                    "parameters": parameters,
                    "confidence": None,
                    "requires_confirmation": response.requires_confirmation,
                    "required_confirmations": response.required_confirmations,
                    "confirmations_provided": response.confirmations_provided,
                    "source": source,
                    "matched_rule": None,
                },
                "outcome": {
                    "accepted": response.accepted,
                    "executed": response.executed,
                    "requires_confirmation": response.requires_confirmation,
                    "required_confirmations": response.required_confirmations,
                    "confirmations_provided": response.confirmations_provided,
                    "state_before": None,
                    "state_after": None,
                    "safety": None,
                    "execution": None,
                    "message": response.message,
                },
            }
        finally:
            node.destroy_node()
            if init_here and rclpy.ok():
                rclpy.shutdown()

    def publish_zero_twist(self, *, topic: str = "/cmd_vel", pulses: int = 5) -> bool:
        if rclpy is None:
            raise RuntimeError(
                "ROS mode requested but rclpy/geometry_msgs are not available in this environment."
            ) from _ROS_IMPORT_ERROR

        init_here = not rclpy.ok()
        if init_here:
            rclpy.init()

        node = rclpy.create_node("voice_gateway_hard_stop_publisher")
        try:
            publisher = node.create_publisher(Twist, topic, 10)
            time.sleep(0.15)
            for _ in range(max(1, pulses)):
                publisher.publish(Twist())
                rclpy.spin_once(node, timeout_sec=0.02)
                time.sleep(0.04)
            return True
        finally:
            node.destroy_node()
            if init_here and rclpy.ok():
                rclpy.shutdown()
