from __future__ import annotations

import json
import time

try:
    from geometry_msgs.msg import Twist
    import rclpy
    from go2_d1_interfaces.srv import SubmitHighLevelCommand
    from std_msgs.msg import String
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
        command_id: str = "",
        parameter_overrides: dict[str, object] | None = None,
        operator_authorization: dict[str, object] | None = None,
    ) -> dict[str, object]:
        if rclpy is None:
            raise RuntimeError(
                "ROS mode requested but rclpy/go2_d1_interfaces are not available in this environment."
            ) from _ROS_IMPORT_ERROR

        # Contexto rclpy propio por llamada: el cliente no debe compartir
        # contexto con el monitor de action_state (su spin concurrente desde
        # otro hilo corrompe el wait set compartido).
        from rclpy.executors import SingleThreadedExecutor

        context = rclpy.Context()
        rclpy.init(context=context)
        node = rclpy.create_node("voice_gateway_service_client", context=context)
        executor = SingleThreadedExecutor(context=context)
        executor.add_node(node)
        try:
            client = node.create_client(SubmitHighLevelCommand, self.service_name)
            if not client.wait_for_service(timeout_sec=3.0):
                raise RuntimeError(f"ROS service {self.service_name} is not available.")

            request = SubmitHighLevelCommand.Request()
            request.text = text
            request.source = source
            request.auto_confirm = auto_confirm
            if hasattr(request, "command_id"):
                request.command_id = str(command_id or "")
            if hasattr(request, "parameter_overrides_json"):
                request.parameter_overrides_json = json.dumps(
                    parameter_overrides or {},
                    ensure_ascii=False,
                    sort_keys=True,
                )
            if hasattr(request, "operator_authorization_json"):
                request.operator_authorization_json = json.dumps(
                    operator_authorization or {},
                    ensure_ascii=True,
                    sort_keys=True,
                    separators=(",", ":"),
                )
            request.confirmation_count = (
                max(0, int(confirmation_count))
                if confirmation_count is not None
                else (1 if auto_confirm else 0)
            )

            future = client.call_async(request)
            executor.spin_until_future_complete(future, timeout_sec=10.0)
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
            try:
                executor.remove_node(node)
                node.destroy_node()
            except Exception:
                pass
            if context.ok():
                rclpy.shutdown(context=context)

    def publish_zero_twist(self, *, topic: str = "/cmd_vel", pulses: int = 5) -> bool:
        if rclpy is None:
            raise RuntimeError(
                "ROS mode requested but rclpy/geometry_msgs are not available in this environment."
            ) from _ROS_IMPORT_ERROR

        # Contexto propio tambien para la parada dura: publicar no requiere
        # spin y no debe interferir con el monitor de runtime.
        context = rclpy.Context()
        rclpy.init(context=context)
        node = rclpy.create_node("voice_gateway_hard_stop_publisher", context=context)
        try:
            publisher = node.create_publisher(Twist, topic, 10)
            time.sleep(0.15)
            for _ in range(max(1, pulses)):
                publisher.publish(Twist())
                time.sleep(0.05)
            return True
        finally:
            try:
                node.destroy_node()
            except Exception:
                pass
            if context.ok():
                rclpy.shutdown(context=context)

    def publish_scan_review(
        self,
        payload: dict[str, object],
        *,
        topic: str = "/tfg/hri/scan_review",
    ) -> bool:
        if rclpy is None:
            raise RuntimeError(
                "ROS mode requested but rclpy/std_msgs are not available in this environment."
            ) from _ROS_IMPORT_ERROR

        context = rclpy.Context()
        rclpy.init(context=context)
        node = rclpy.create_node("voice_gateway_scan_review_publisher", context=context)
        try:
            publisher = node.create_publisher(String, topic, 10)
            message = String(
                data=json.dumps(payload, ensure_ascii=False, sort_keys=True)
            )
            time.sleep(0.15)
            for _ in range(3):
                publisher.publish(message)
                time.sleep(0.05)
            return True
        finally:
            try:
                node.destroy_node()
            except Exception:
                pass
            if context.ok():
                rclpy.shutdown(context=context)
