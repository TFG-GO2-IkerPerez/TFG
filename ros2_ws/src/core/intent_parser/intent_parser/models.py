from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class CommandAction(str, Enum):
    MOVE_FORWARD = "move_forward"
    MOVE_BACKWARD = "move_backward"
    TURN_LEFT = "turn_left"
    TURN_RIGHT = "turn_right"
    GO_TO_POSE = "go_to_pose"
    RETURN_HOME = "return_home"
    APPROACH_MARKER = "approach_marker"
    PATROL_ROUTE = "patrol_route"
    STOP = "stop"
    ARM_READY = "arm_ready"
    ARM_STOW = "arm_stow"
    GRIPPER_OPEN = "gripper_open"
    GRIPPER_CLOSE = "gripper_close"
    INSPECT = "inspect"
    INSPECT_MARKER = "inspect_marker"
    PICK_MARKER_OBJECT = "pick_marker_object"
    TAKE_SNAPSHOT = "take_snapshot"
    STATUS = "status"
    UNKNOWN = "unknown"


class CommandTarget(str, Enum):
    BASE = "base"
    ARM = "arm"
    VISION = "vision"
    SYSTEM = "system"
    TASK = "task"
    UNKNOWN = "unknown"


class HighLevelCommand(BaseModel):
    raw_text: str
    normalized_text: str
    action: CommandAction = CommandAction.UNKNOWN
    target: CommandTarget = CommandTarget.UNKNOWN
    parameters: dict[str, Any] = Field(default_factory=dict)
    confidence: float = 0.0
    requires_confirmation: bool = False
    source: str = "text"
    matched_rule: str | None = None
