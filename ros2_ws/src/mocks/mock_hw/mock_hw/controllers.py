from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from intent_parser import CommandAction, HighLevelCommand


class MockHardwareRuntime:
    def __init__(self, log_path: Path | None = None) -> None:
        self.log_path = log_path
        self.base_state = {"x_m": 0.0, "heading_deg": 0.0, "moving": False}
        self.arm_state = {"pose": "stowed", "gripper_open": True}
        self.execution_log: list[dict[str, object]] = []

    def execute(self, command: HighLevelCommand) -> dict[str, object]:
        timestamp = datetime.now(timezone.utc).isoformat()

        if command.action == CommandAction.MOVE_FORWARD:
            self.base_state["x_m"] += float(command.parameters.get("distance_m", 0.0))
            self.base_state["moving"] = True
        elif command.action == CommandAction.MOVE_BACKWARD:
            self.base_state["x_m"] -= float(command.parameters.get("distance_m", 0.0))
            self.base_state["moving"] = True
        elif command.action == CommandAction.TURN_LEFT:
            self.base_state["heading_deg"] += float(
                command.parameters.get("degrees", 0.0)
            )
            self.base_state["moving"] = True
        elif command.action == CommandAction.TURN_RIGHT:
            self.base_state["heading_deg"] -= float(
                command.parameters.get("degrees", 0.0)
            )
            self.base_state["moving"] = True
        elif command.action == CommandAction.STOP:
            self.base_state["moving"] = False
        elif command.action == CommandAction.ARM_READY:
            self.arm_state["pose"] = "ready"
        elif command.action == CommandAction.ARM_STOW:
            self.arm_state["pose"] = "stowed"
        elif command.action == CommandAction.GRIPPER_OPEN:
            self.arm_state["gripper_open"] = True
        elif command.action == CommandAction.GRIPPER_CLOSE:
            self.arm_state["gripper_open"] = False
        elif command.action == CommandAction.INSPECT:
            self.arm_state["pose"] = "inspection"
            self.base_state["moving"] = False

        record = {
            "timestamp": timestamp,
            "action": command.action.value,
            "target": command.target.value,
            "parameters": deepcopy(command.parameters),
            "base_state": deepcopy(self.base_state),
            "arm_state": deepcopy(self.arm_state),
        }
        self.execution_log.append(record)
        self._persist(record)
        return record

    def snapshot(self) -> dict[str, object]:
        return {
            "base_state": deepcopy(self.base_state),
            "arm_state": deepcopy(self.arm_state),
            "executions": deepcopy(self.execution_log[-20:]),
        }

    def _persist(self, record: dict[str, object]) -> None:
        if not self.log_path:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
