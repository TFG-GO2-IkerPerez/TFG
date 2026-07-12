from __future__ import annotations

import json
import math
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from intent_parser import CommandAction, HighLevelCommand, RuleIntentParser
from safety_supervisor import SafetyDecision
from std_msgs.msg import String

from .live_motion_safety import LiveMotionSafetyState
from .manager import CommandOutcome, TaskManager
from .ros_adapter import build_outcome_message, dump_execution, dump_parameters
from .runtime import UnitreeRealRuntime

try:
    import rclpy
    from go2_d1_interfaces.msg import (
        ExecutionResult,
        HighLevelCommand as HighLevelCommandMsg,
    )
    from go2_d1_interfaces.srv import SubmitHighLevelCommand
    from nav_msgs.msg import Odometry
    from rclpy.node import Node
    from sensor_msgs.msg import LaserScan
    from std_msgs.msg import Float32
except ImportError as exc:  # pragma: no cover - exercised only in ROS-capable envs
    rclpy = None
    Node = object  # type: ignore[assignment]
    _ROS_IMPORT_ERROR = exc
else:
    _ROS_IMPORT_ERROR = None


PERCEPTION_INVENTORY_SCHEMA = "tfg.perception.inventory.v1"
PERCEPTION_INVENTORY_TOPIC = "/tfg/perception/detections"
SCAN_REVIEW_TOPIC = "/tfg/hri/scan_review"
OBJECT_MOTION_ACTIONS = frozenset(
    {
        CommandAction.FIND_VISUAL_TARGET,
        CommandAction.PUSH_OBJECT,
        CommandAction.GRASP_OBJECT,
        CommandAction.PRESS_BUTTON,
    }
)
TRUSTED_SPATIAL_SOURCES = frozenset(
    {
        "depth_camera_info_tf",
        "depth_tf",
        "yolo26_depth_camera_info_tf",
        "lidar_fusion",
        "pointcloud_fusion",
        "scan_fusion",
        "yolo26_lidar_fusion",
        "semantic_discovery_ground_truth",
    }
)
REQUIRED_AFFORDANCE = {
    CommandAction.FIND_VISUAL_TARGET: "approach",
    CommandAction.PUSH_OBJECT: "push_object",
    CommandAction.GRASP_OBJECT: "grasp_object",
    CommandAction.PRESS_BUTTON: "press_button",
}
AUTHORITATIVE_PARAMETER_KEYS = frozenset(
    {
        "object_id",
        "target_name",
        "object_class",
        "color",
        "perception_source",
        "perception_confidence",
        "perception_validated",
        "x_m",
        "y_m",
        "yaw_deg",
        "approach_goal",
    }
)


@dataclass(frozen=True)
class TargetResolution:
    parameters: dict[str, object] | None
    reason: str | None = None

    @property
    def allowed(self) -> bool:
        return self.parameters is not None


def _parse_timestamp(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _float_or_none(value: object) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _authoritative_parameters(item: dict[str, object]) -> dict[str, object]:
    object_id = str(item.get("object_id") or "").strip()
    parameters: dict[str, object] = {
        "object_id": object_id,
        "target_name": object_id,
        "object_class": str(item.get("object_class") or "unknown"),
        "color": str(item.get("color") or ""),
        "perception_source": str(item.get("source") or ""),
        "perception_confidence": max(
            0.0, min(1.0, _float_or_none(item.get("confidence")) or 0.0)
        ),
        "perception_validated": True,
    }
    approach_goal = item.get("approach_goal")
    if isinstance(approach_goal, dict):
        for key in ("x_m", "y_m", "yaw_deg"):
            value = _float_or_none(approach_goal.get(key))
            if value is not None:
                parameters[key] = value
    for key in ("x_m", "y_m"):
        if key not in parameters:
            value = _float_or_none(item.get(key))
            if value is not None:
                parameters[key] = value
    return parameters


def resolve_authoritative_target(
    command: HighLevelCommand,
    selectors: dict[str, object],
    inventory: dict[str, object] | None,
    *,
    received_age_s: float | None,
    max_age_s: float,
    target_mode: str,
    now: datetime | None = None,
) -> TargetResolution:
    if command.action not in OBJECT_MOTION_ACTIONS:
        return TargetResolution(parameters={})
    if not isinstance(inventory, dict):
        return TargetResolution(
            parameters=None,
            reason="No hay inventario perceptivo local; realiza primero el barrido 360.",
        )
    if (
        inventory.get("schema") != PERCEPTION_INVENTORY_SCHEMA
        or inventory.get("available") is not True
    ):
        return TargetResolution(
            parameters=None,
            reason="El inventario perceptivo local no esta disponible; realiza primero el barrido 360.",
        )

    updated_at = _parse_timestamp(inventory.get("updated_at"))
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    inventory_age_s = (
        (current.astimezone(timezone.utc) - updated_at).total_seconds()
        if updated_at is not None
        else None
    )
    if (
        inventory_age_s is None
        or inventory_age_s < -5.0
        or inventory_age_s > max_age_s
        or received_age_s is None
        or received_age_s > max_age_s
    ):
        return TargetResolution(
            parameters=None,
            reason="El inventario perceptivo local esta caducado; repite el barrido 360.",
        )
    hardware = target_mode.strip().upper().startswith("HARDWARE")
    if hardware and bool(inventory.get("requires_real_perception_replacement")):
        return TargetResolution(
            parameters=None,
            reason="El inventario simulado no autoriza movimiento real; ejecuta percepcion real y repite el barrido.",
        )
    if hardware and (
        not bool(inventory.get("scan_coverage_complete"))
        or not bool(inventory.get("operator_accepted"))
        or bool(inventory.get("must_rescan", True))
    ):
        return TargetResolution(
            parameters=None,
            reason=(
                "El inventario real no acredita barrido completo y aceptado; "
                "realiza o revisa el barrido 360 antes de mover el robot."
            ),
        )

    raw_detections = inventory.get("detections")
    detections = (
        [dict(item) for item in raw_detections if isinstance(item, dict)]
        if isinstance(raw_detections, list)
        else []
    )
    requested_id = str(selectors.get("object_id") or "").strip()
    command_class = str(command.parameters.get("object_class") or "").strip().lower()
    requested_class = str(selectors.get("object_class") or "").strip().lower()
    object_class = command_class or requested_class
    command_color = str(command.parameters.get("color") or "").strip().lower()
    requested_color = str(selectors.get("color") or "").strip().lower()
    color = command_color or requested_color

    if requested_id:
        matches = [
            item
            for item in detections
            if str(item.get("object_id") or "").strip() == requested_id
        ]
        if not matches:
            return TargetResolution(
                parameters=None,
                reason="El object_id solicitado no existe en el inventario local; repite el barrido 360.",
            )
    else:
        matches = detections
        if object_class:
            matches = [
                item
                for item in matches
                if str(item.get("object_class") or "").strip().lower() == object_class
            ]
        if color:
            matches = [
                item
                for item in matches
                if str(item.get("color") or "").strip().lower() == color
            ]
        if not object_class and not color:
            return TargetResolution(
                parameters=None,
                reason=(
                    "La orden no identifica un objeto verificable; realiza un "
                    "barrido y selecciona un objetivo concreto."
                ),
            )

    if len(matches) != 1:
        reason = (
            "No hay un objeto local que coincida con la orden; repite el barrido 360."
            if not matches
            else (
                "El objetivo es ambiguo en el inventario local; selecciona una "
                "instancia concreta tras repetir el barrido."
            )
        )
        return TargetResolution(parameters=None, reason=reason)

    selected = matches[0]
    if not str(selected.get("object_id") or "").strip():
        return TargetResolution(
            parameters=None,
            reason="La deteccion local no tiene object_id estable; repite el barrido antes de actuar.",
        )
    selected_class = str(selected.get("object_class") or "").strip().lower()
    selected_color = str(selected.get("color") or "").strip().lower()
    if (object_class and selected_class != object_class) or (
        color and selected_color != color
    ):
        return TargetResolution(
            parameters=None,
            reason=(
                "El object_id no coincide con la clase o color solicitados; "
                "actualiza el inventario antes de actuar."
            ),
        )
    if bool(selected.get("ambiguous")):
        return TargetResolution(
            parameters=None,
            reason=(
                "La deteccion local sigue marcada como ambigua; repite el barrido "
                "y desambigua antes de mover el robot."
            ),
        )
    object_age_s = _float_or_none(selected.get("last_seen_age_s"))
    if (
        bool(selected.get("stale", False))
        or selected.get("observed_in_current_frame") is False
        or (
            object_age_s is not None
            and (object_age_s < 0.0 or object_age_s > max_age_s)
        )
    ):
        return TargetResolution(
            parameters=None,
            reason="El objeto ya no esta observado con frescura suficiente; repite el barrido 360.",
        )

    source = str(selected.get("source") or "").strip().lower()
    trusted_source = source in TRUSTED_SPATIAL_SOURCES and not (
        hardware and source == "semantic_discovery_ground_truth"
    )
    has_pose = (
        _float_or_none(selected.get("x_m")) is not None
        and _float_or_none(selected.get("y_m")) is not None
    )
    approach_goal = selected.get("approach_goal")
    if isinstance(approach_goal, dict):
        has_pose = has_pose or (
            _float_or_none(approach_goal.get("x_m")) is not None
            and _float_or_none(approach_goal.get("y_m")) is not None
        )
    motion_ready = (
        selected.get("localized") is True
        and selected.get("validated") is True
        and selected.get("motion_target_ready") is True
        and trusted_source
        and has_pose
    )
    if not motion_ready:
        return TargetResolution(
            parameters=None,
            reason=(
                "El objetivo local no tiene localizacion espacial validada; "
                "repite el barrido antes de mover el robot."
            ),
        )

    required_affordance = REQUIRED_AFFORDANCE[command.action]
    affordances = selected.get("affordances")
    if not isinstance(affordances, list) or required_affordance not in {
        str(value) for value in affordances
    }:
        return TargetResolution(
            parameters=None,
            reason="El inventario local no autoriza esa accion para el objeto seleccionado.",
        )
    return TargetResolution(parameters=_authoritative_parameters(selected))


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
        self.declare_parameter("perception_inventory_topic", PERCEPTION_INVENTORY_TOPIC)
        self.declare_parameter("scan_review_topic", SCAN_REVIEW_TOPIC)
        self.declare_parameter("scan_topic", "/scan")
        self.declare_parameter("odom_topic", "/odom")
        self.declare_parameter("health_topic", "/tfg/go2/health")
        self.declare_parameter("motion_mode_topic", "/tfg/go2/motion_mode")
        self.declare_parameter(
            "localization_quality_topic", "/tfg/go2/localization_quality"
        )
        self.declare_parameter("safety_ack_topic", "/tfg/go2/safety_ack")

        self.parser = RuleIntentParser()
        log_path = Path(self.get_parameter("command_log_path").value)
        target_mode = os.getenv("TFG_TARGET_MODE", "SIMULATION").strip().upper()
        self.target_mode = target_mode
        self.live_motion_safety = (
            LiveMotionSafetyState(
                odom_max_age_s=float(os.getenv("TFG_GO2_ODOM_MAX_AGE_S", "0.5"))
            )
            if target_mode.startswith("HARDWARE")
            else None
        )
        hardware_runtime = (
            UnitreeRealRuntime(
                odom_freshness_provider=self.live_motion_safety.odom_age_s,
                odom_pose_provider=self.live_motion_safety.pose,
                motion_safety_gate=self.live_motion_safety.gate,
            )
            if self.live_motion_safety is not None
            else None
        )
        self.task_manager = TaskManager(
            log_path=log_path,
            hardware_runtime=hardware_runtime,
        )

        command_topic = self.get_parameter("command_topic").value
        result_topic = self.get_parameter("result_topic").value
        status_topic = self.get_parameter("status_topic").value
        service_name = self.get_parameter("service_name").value
        perception_inventory_topic = self.get_parameter(
            "perception_inventory_topic"
        ).value
        scan_review_topic = self.get_parameter("scan_review_topic").value
        default_inventory_max_age_s = (
            5.0 if target_mode.startswith("HARDWARE") else 300.0
        )
        self.perception_inventory_max_age_s = float(
            os.getenv(
                "TFG_PERCEPTION_INVENTORY_MAX_AGE_S",
                str(default_inventory_max_age_s),
            )
        )
        self._perception_lock = threading.RLock()
        self._perception_inventory: dict[str, object] | None = None
        self._perception_received_monotonic: float | None = None
        self._scan_review: dict[str, object] = {
            "scan_coverage_complete": False,
            "operator_accepted": False,
            "must_rescan": True,
            "inventory_updated_at": None,
        }

        self.command_publisher = self.create_publisher(
            HighLevelCommandMsg, command_topic, 10
        )
        self.result_publisher = self.create_publisher(ExecutionResult, result_topic, 10)
        self.status_publisher = self.create_publisher(String, status_topic, 10)
        self.perception_inventory_subscription = self.create_subscription(
            String,
            perception_inventory_topic,
            self._handle_perception_inventory,
            10,
        )
        self.scan_review_subscription = self.create_subscription(
            String,
            scan_review_topic,
            self._handle_scan_review,
            10,
        )
        self.live_safety_subscriptions: list[object] = []
        if self.live_motion_safety is not None:
            self.live_safety_subscriptions.extend(
                [
                    self.create_subscription(
                        LaserScan,
                        self.get_parameter("scan_topic").value,
                        self._handle_safety_scan,
                        10,
                    ),
                    self.create_subscription(
                        Odometry,
                        self.get_parameter("odom_topic").value,
                        self._handle_safety_odom,
                        10,
                    ),
                    self.create_subscription(
                        String,
                        self.get_parameter("health_topic").value,
                        self._handle_safety_health,
                        10,
                    ),
                    self.create_subscription(
                        String,
                        self.get_parameter("motion_mode_topic").value,
                        self._handle_motion_mode,
                        10,
                    ),
                    self.create_subscription(
                        Float32,
                        self.get_parameter("localization_quality_topic").value,
                        self._handle_localization_quality,
                        10,
                    ),
                    self.create_subscription(
                        String,
                        self.get_parameter("safety_ack_topic").value,
                        self._handle_safety_ack,
                        10,
                    ),
                ]
            )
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
        resolution = self._resolve_command_target(command, parameter_overrides)
        if resolution.allowed and resolution.parameters:
            command.parameters = {
                key: value
                for key, value in command.parameters.items()
                if key not in AUTHORITATIVE_PARAMETER_KEYS
            }
            command.parameters = {
                **command.parameters,
                **resolution.parameters,
            }

        confirmation_count = (
            request.confirmation_count if request.confirmation_count > 0 else None
        )
        if resolution.allowed:
            outcome = self.task_manager.handle_command(
                command,
                auto_confirm=request.auto_confirm,
                confirmation_count=confirmation_count,
            )
        else:
            outcome = self._blocked_outcome(
                resolution.reason or "Objetivo perceptivo no autorizado.",
                auto_confirm=bool(request.auto_confirm),
                confirmation_count=confirmation_count,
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
            "object_class",
            "color",
        }
        return {
            str(key): value
            for key, value in payload.items()
            if str(key) in allowed_keys
        }

    def _handle_perception_inventory(self, message: String) -> None:
        try:
            payload = json.loads(message.data)
            if not isinstance(payload, dict):
                raise ValueError("el inventario no es un objeto JSON")
        except (json.JSONDecodeError, ValueError) as exc:
            with self._perception_lock:
                self._perception_inventory = None
                self._perception_received_monotonic = None
            self.get_logger().warning(f"Inventario perceptivo invalido: {exc}")
            return
        with self._perception_lock:
            self._perception_inventory = dict(payload)
            self._perception_received_monotonic = time.monotonic()

    def _handle_scan_review(self, message: String) -> None:
        try:
            payload = json.loads(message.data)
            if not isinstance(payload, dict):
                raise ValueError("la revision no es un objeto JSON")
            inventory_updated_at = str(
                payload.get("inventory_updated_at") or ""
            ).strip()
            if not inventory_updated_at:
                raise ValueError("falta inventory_updated_at")
            coverage = payload.get("scan_coverage_complete") is True
            accepted = payload.get("operator_accepted") is True
        except (json.JSONDecodeError, ValueError) as exc:
            with self._perception_lock:
                self._scan_review = {
                    "scan_coverage_complete": False,
                    "operator_accepted": False,
                    "must_rescan": True,
                    "inventory_updated_at": None,
                }
            self.get_logger().warning(f"Revision de barrido invalida: {exc}")
            return
        with self._perception_lock:
            self._scan_review = {
                "scan_coverage_complete": coverage,
                "operator_accepted": accepted,
                "must_rescan": not (coverage and accepted),
                "inventory_updated_at": inventory_updated_at,
            }

    def _handle_safety_scan(self, message: LaserScan) -> None:
        if self.live_motion_safety is None:
            return
        self.live_motion_safety.update_scan(
            message.ranges,
            angle_min=float(message.angle_min),
            angle_increment=float(message.angle_increment),
            range_min=float(message.range_min),
            range_max=float(message.range_max),
        )

    def _handle_safety_odom(self, message: Odometry) -> None:
        if self.live_motion_safety is None:
            return
        position = message.pose.pose.position
        self.live_motion_safety.update_odom(
            x_m=float(position.x),
            y_m=float(position.y),
        )

    def _handle_safety_health(self, message: String) -> None:
        if self.live_motion_safety is None:
            return
        try:
            payload = json.loads(message.data)
            if not isinstance(payload, dict):
                raise ValueError("health no es un objeto")
        except (json.JSONDecodeError, ValueError) as exc:
            self.get_logger().warning(f"Estado Go2 invalido: {exc}")
            return
        battery = _float_or_none(payload.get("battery_soc"))
        if battery is not None and battery > 1.0:
            battery /= 100.0
        temperature = _float_or_none(payload.get("motor_temp_c"))
        temperatures = payload.get("motor_temperatures_c")
        if temperature is None and isinstance(temperatures, list):
            parsed = [_float_or_none(value) for value in temperatures]
            valid = [value for value in parsed if value is not None]
            temperature = max(valid) if valid else None
        self.live_motion_safety.update_health(
            battery_soc=battery,
            motor_temp_c=temperature,
            fault=bool(payload.get("fault", False)),
        )

    def _handle_motion_mode(self, message: String) -> None:
        if self.live_motion_safety is None:
            return
        mode = message.data
        try:
            payload = json.loads(message.data)
            if isinstance(payload, dict):
                mode = str(payload.get("mode") or "")
        except json.JSONDecodeError:
            pass
        self.live_motion_safety.update_motion_mode(mode)

    def _handle_localization_quality(self, message: Float32) -> None:
        if self.live_motion_safety is not None:
            self.live_motion_safety.update_localization_quality(float(message.data))

    def _handle_safety_ack(self, message: String) -> None:
        if self.live_motion_safety is None:
            return
        try:
            payload = json.loads(message.data)
            if not isinstance(payload, dict):
                raise ValueError("ack no es un objeto")
        except (json.JSONDecodeError, ValueError) as exc:
            self.get_logger().warning(f"Reconocimiento de seguridad invalido: {exc}")
            return
        result = self.live_motion_safety.acknowledge(
            link=payload.get("link") is True,
            obstacle=payload.get("obstacle") is True,
            health=payload.get("health") is True,
        )
        self.get_logger().info(f"Reconocimiento de seguridad: {result}")

    def _resolve_command_target(
        self,
        command: HighLevelCommand,
        selectors: dict[str, object],
    ) -> TargetResolution:
        if command.action not in OBJECT_MOTION_ACTIONS:
            return TargetResolution(parameters={})
        with self._perception_lock:
            inventory = (
                dict(self._perception_inventory)
                if self._perception_inventory is not None
                else None
            )
            received_at = self._perception_received_monotonic
            review = dict(self._scan_review)
        if inventory is not None:
            reviewed_inventory = str(review.get("inventory_updated_at") or "")
            current_inventory = str(inventory.get("updated_at") or "")
            review_matches = (
                bool(reviewed_inventory) and reviewed_inventory == current_inventory
            )
            inventory.update(
                {
                    "scan_coverage_complete": bool(
                        review.get("scan_coverage_complete") and review_matches
                    ),
                    "operator_accepted": bool(
                        review.get("operator_accepted") and review_matches
                    ),
                    "must_rescan": bool(review.get("must_rescan", True))
                    or not review_matches,
                }
            )
        received_age_s = (
            max(0.0, time.monotonic() - received_at)
            if received_at is not None
            else None
        )
        return resolve_authoritative_target(
            command,
            selectors,
            inventory,
            received_age_s=received_age_s,
            max_age_s=self.perception_inventory_max_age_s,
            target_mode=self.target_mode,
        )

    def _blocked_outcome(
        self,
        reason: str,
        *,
        auto_confirm: bool,
        confirmation_count: int | None,
    ) -> CommandOutcome:
        confirmations_provided = (
            int(confirmation_count)
            if confirmation_count is not None
            else (1 if auto_confirm else 0)
        )
        outcome = CommandOutcome(
            accepted=False,
            executed=False,
            requires_confirmation=False,
            confirmations_provided=confirmations_provided,
            state_before=self.task_manager.state,
            state_after=self.task_manager.state,
            safety=SafetyDecision(
                allowed=False,
                safety_level="blocked",
                reason=reason,
            ),
        )
        self.task_manager.last_outcome = outcome
        return outcome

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
