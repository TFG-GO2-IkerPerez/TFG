from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, constr


# ROS 2 Humble ships Pydantic 1.8, which does not enforce Field(max_length=...)
# on PEP 604 optional strings. A constrained type keeps the same validation in
# both the ROS system interpreter and the project's Pydantic 2 environment.
CommandId = constr(max_length=128)


class CommandAction(str, Enum):
    MOVE_FORWARD = "move_forward"
    MOVE_BACKWARD = "move_backward"
    TURN_LEFT = "turn_left"
    TURN_RIGHT = "turn_right"
    GO_TO_POSE = "go_to_pose"
    RETURN_HOME = "return_home"
    APPROACH_MARKER = "approach_marker"
    FIND_VISUAL_TARGET = "find_visual_target"
    PATROL_ROUTE = "patrol_route"
    PATROL_HAZARDOUS_ZONES = "patrol_hazardous_zones"
    EXPLORE_ENVIRONMENT = "explore_environment"
    GUIDED_DEMO_ROUTE = "guided_demo_route"
    CONTINUE_GUIDED_ROUTE = "continue_guided_route"
    EMERGENCY_ABORT_TO_SAFE_ZONE = "emergency_abort_to_safe_zone"
    INSPECT_HAZARD_ZONE = "inspect_hazard_zone"
    GO_TO_CHARGING_STATION = "go_to_charging_station"
    STOP = "stop"
    ARM_READY = "arm_ready"
    ARM_STOW = "arm_stow"
    GRIPPER_OPEN = "gripper_open"
    GRIPPER_CLOSE = "gripper_close"
    INSPECT = "inspect"
    INSPECT_MARKER = "inspect_marker"
    PICK_MARKER_OBJECT = "pick_marker_object"
    PUSH_OBJECT = "push_object"
    GRASP_OBJECT = "grasp_object"
    PRESS_BUTTON = "press_button"
    TAKE_SNAPSHOT = "take_snapshot"
    STATUS = "status"
    REPORT_STATUS = "report_status"
    UNKNOWN = "unknown"


class CommandTarget(str, Enum):
    BASE = "base"
    ARM = "arm"
    VISION = "vision"
    SYSTEM = "system"
    TASK = "task"
    UNKNOWN = "unknown"


class HighLevelCommand(BaseModel):
    # Correlacion interna extremo a extremo. Se excluye del contrato semantico
    # publico para que ningun modelo pueda elegir o falsificar el identificador.
    command_id: Optional[CommandId] = Field(default=None, exclude=True)
    # Comprobante interno emitido por el gateway tras dos peticiones humanas
    # separadas. No pertenece al contrato semantico ni puede elegirlo un modelo.
    operator_authorization: Optional[dict[str, Any]] = Field(default=None, exclude=True)
    raw_text: str
    normalized_text: str
    action: CommandAction = CommandAction.UNKNOWN
    target: CommandTarget = CommandTarget.UNKNOWN
    parameters: dict[str, Any] = Field(default_factory=dict)
    confidence: float = 0.0
    requires_confirmation: bool = False
    source: str = "text"
    matched_rule: Optional[str] = None
