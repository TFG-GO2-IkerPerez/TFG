from __future__ import annotations

import json
import os
from pathlib import Path

from intent_parser import HighLevelCommand, RuleIntentParser
from std_msgs.msg import String

from .manager import TaskManager
from .ros_adapter import build_outcome_message, dump_execution, dump_parameters

try:
    import rclpy
    from go2_d1_interfaces.msg import (
        ExecutionResult,
        HighLevelCommand as HighLevelCommandMsg,
    )
    from go2_d1_interfaces.srv import SubmitHighLevelCommand
    from rclpy.node import Node
except ImportError as exc:  # pragma: no cover - exercised only in ROS-capable envs
    rclpy = None
    Node = object  # type: ignore[assignment]
    _ROS_IMPORT_ERROR = exc
else:
    _ROS_IMPORT_ERROR = None


class VoiceOrchestratorNode(
    Node
):  # pragma: no cover - integration-tested only in ROS-capable envs
    def __init__(self) -> None:
        super().__init__("voice_orchestrator")

        default_log_path = os.getenv(
            "TFG_COMMAND_LOG_PATH", "/tmp/tfg_command_log.jsonl"
        )
        self.declare_parameter("command_log_path", default_log_path)
        self.declare_parameter("command_topic", "/hri/high_level_command")
        self.declare_parameter("result_topic", "/hri/execution_result")
        self.declare_parameter("status_topic", "/hri/state_snapshot")
        self.declare_parameter("service_name", "/hri/submit_high_level_command")

        self.parser = RuleIntentParser()
        log_path = Path(self.get_parameter("command_log_path").value)
        self.task_manager = TaskManager(log_path=log_path)

        command_topic = self.get_parameter("command_topic").value
        result_topic = self.get_parameter("result_topic").value
        status_topic = self.get_parameter("status_topic").value
        service_name = self.get_parameter("service_name").value

        self.command_publisher = self.create_publisher(
            HighLevelCommandMsg, command_topic, 10
        )
        self.result_publisher = self.create_publisher(ExecutionResult, result_topic, 10)
        self.status_publisher = self.create_publisher(String, status_topic, 10)
        self.service = self.create_service(
            SubmitHighLevelCommand,
            service_name,
            self._handle_submit_high_level_command,
        )

        self.get_logger().info(
            f"Voice orchestrator ready on {service_name} publishing to {command_topic} and {result_topic}"
        )

    def _handle_submit_high_level_command(self, request, response):
        source = request.source or "ros_service"
        command = self.parser.parse(request.text, source=source)
        parameter_overrides = self._safe_parameter_overrides(
            str(getattr(request, "parameter_overrides_json", "") or "")
        )
        if parameter_overrides:
            command.parameters = {
                **command.parameters,
                **parameter_overrides,
            }

        outcome = self.task_manager.handle_command(
            command,
            auto_confirm=request.auto_confirm,
            confirmation_count=(
                request.confirmation_count if request.confirmation_count > 0 else None
            ),
        )
        if outcome.executed:
            command_msg = self._command_to_msg(command)
            if hasattr(command_msg, "command_id"):
                command_msg.command_id = str(getattr(request, "command_id", "") or "")
            self.command_publisher.publish(command_msg)
        self.result_publisher.publish(self._outcome_to_msg(outcome))
        self.status_publisher.publish(
            String(
                data=json.dumps(
                    self.task_manager.snapshot(), ensure_ascii=False, sort_keys=True
                )
            )
        )

        response.accepted = outcome.accepted
        response.executed = outcome.executed
        response.requires_confirmation = outcome.requires_confirmation
        response.required_confirmations = outcome.required_confirmations
        response.confirmations_provided = outcome.confirmations_provided
        response.action = command.action.value
        response.target = command.target.value
        response.normalized_text = command.normalized_text
        response.parameters_json = dump_parameters(command)
        response.message = build_outcome_message(command, outcome)
        return response

    def _safe_parameter_overrides(self, raw_json: str) -> dict[str, object]:
        if not raw_json:
            return {}
        try:
            payload = json.loads(raw_json)
        except json.JSONDecodeError:
            self.get_logger().warning("parameter_overrides_json invalido; se ignora.")
            return {}
        if not isinstance(payload, dict):
            return {}
        allowed_keys = {
            "object_id",
            "target_name",
            "object_class",
            "color",
            "perception_source",
            "perception_confidence",
            "perception_validated",
        }
        filtered = {
            str(key): value
            for key, value in payload.items()
            if str(key) in allowed_keys
        }
        if filtered and (
            not bool(filtered.get("perception_validated"))
            or not str(filtered.get("object_id") or "").strip()
        ):
            self.get_logger().warning(
                "Override perceptivo descartado: falta object_id validado."
            )
            return {}
        return filtered

    def _command_to_msg(self, command: HighLevelCommand) -> HighLevelCommandMsg:
        msg = HighLevelCommandMsg()
        msg.stamp = self.get_clock().now().to_msg()
        msg.source = command.source
        msg.raw_text = command.raw_text
        msg.normalized_text = command.normalized_text
        msg.action = command.action.value
        msg.target = command.target.value
        msg.parameters_json = dump_parameters(command)
        msg.confidence = float(command.confidence)
        msg.requires_confirmation = bool(command.requires_confirmation)
        return msg

    def _outcome_to_msg(self, outcome) -> ExecutionResult:
        msg = ExecutionResult()
        msg.stamp = self.get_clock().now().to_msg()
        msg.accepted = outcome.accepted
        msg.executed = outcome.executed
        msg.requires_confirmation = outcome.requires_confirmation
        msg.required_confirmations = outcome.required_confirmations
        msg.confirmations_provided = outcome.confirmations_provided
        msg.safety_level = outcome.safety.safety_level
        msg.reason = outcome.safety.reason or ""
        msg.state_before = outcome.state_before
        msg.state_after = outcome.state_after
        msg.execution_json = dump_execution(outcome)
        return msg


def main() -> None:  # pragma: no cover - integration-tested only in ROS-capable envs
    if rclpy is None:
        raise RuntimeError(
            "rclpy and go2_d1_interfaces are required to run voice_orchestrator."
        ) from _ROS_IMPORT_ERROR

    rclpy.init()
    node = VoiceOrchestratorNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
