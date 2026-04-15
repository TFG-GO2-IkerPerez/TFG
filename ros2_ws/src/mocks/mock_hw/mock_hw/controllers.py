from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from intent_parser import CommandAction, HighLevelCommand


class MockGo2State:
    def __init__(self) -> None:
        self._state = {"x_m": 0.0, "heading_deg": 0.0, "moving": False}

    def apply(self, command: HighLevelCommand) -> None:
        if command.action == CommandAction.MOVE_FORWARD:
            self._state["x_m"] += float(command.parameters.get("distance_m", 0.0))
            self._state["moving"] = True
        elif command.action == CommandAction.MOVE_BACKWARD:
            self._state["x_m"] -= float(command.parameters.get("distance_m", 0.0))
            self._state["moving"] = True
        elif command.action == CommandAction.TURN_LEFT:
            self._state["heading_deg"] += float(command.parameters.get("degrees", 0.0))
            self._state["moving"] = True
        elif command.action == CommandAction.TURN_RIGHT:
            self._state["heading_deg"] -= float(command.parameters.get("degrees", 0.0))
            self._state["moving"] = True
        elif command.action in (CommandAction.STOP, CommandAction.INSPECT):
            self._state["moving"] = False

    def snapshot(self) -> dict[str, object]:
        return deepcopy(self._state)


class MockD1State:
    def __init__(self) -> None:
        self._state = {"pose": "stowed", "gripper_open": True}

    def apply(self, command: HighLevelCommand) -> None:
        if command.action == CommandAction.ARM_READY:
            self._state["pose"] = "ready"
        elif command.action == CommandAction.ARM_STOW:
            self._state["pose"] = "stowed"
        elif command.action == CommandAction.GRIPPER_OPEN:
            self._state["gripper_open"] = True
        elif command.action == CommandAction.GRIPPER_CLOSE:
            self._state["gripper_open"] = False
        elif command.action == CommandAction.INSPECT:
            self._state["pose"] = "inspection"

    def snapshot(self) -> dict[str, object]:
        return deepcopy(self._state)


class MockExecutionFeed:
    def __init__(self) -> None:
        self._records: list[dict[str, object]] = []

    def append(self, record: dict[str, object]) -> None:
        self._records.append(deepcopy(record))

    def snapshot(self, *, limit: int = 20) -> list[dict[str, object]]:
        return deepcopy(self._records[-limit:])


class MockHardwareRuntime:
    def __init__(self, log_path: Path | None = None) -> None:
        self.log_path = log_path
        self.go2_state = MockGo2State()
        self.d1_state = MockD1State()
        self.execution_feed = MockExecutionFeed()

    def execute(self, command: HighLevelCommand) -> dict[str, object]:
        timestamp = datetime.now(timezone.utc).isoformat()
        self.go2_state.apply(command)
        self.d1_state.apply(command)

        record = {
            "timestamp": timestamp,
            "action": command.action.value,
            "target": command.target.value,
            "parameters": deepcopy(command.parameters),
            "base_state": self.go2_state.snapshot(),
            "arm_state": self.d1_state.snapshot(),
        }
        self.execution_feed.append(record)
        self._persist(record)
        return record

    def snapshot(self) -> dict[str, object]:
        return {
            "base_state": self.go2_state.snapshot(),
            "arm_state": self.d1_state.snapshot(),
            "executions": self.execution_feed.snapshot(),
        }

    def _persist(self, record: dict[str, object]) -> None:
        if not self.log_path:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
