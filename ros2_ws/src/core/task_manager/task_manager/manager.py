from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel

from intent_parser import HighLevelCommand
from safety_supervisor import SafetyDecision, SafetySupervisor

from .runtime import HARDWARE_PROFILE_MODES, HardwareRuntime, UnitreeRealRuntime


def _dump_model(model: BaseModel) -> dict[str, object]:
    if hasattr(model, "model_dump"):
        return model.model_dump()
    return model.dict()


class CommandOutcome(BaseModel):
    accepted: bool
    executed: bool
    requires_confirmation: bool
    state_before: str
    state_after: str
    safety: SafetyDecision
    execution: dict[str, object] | None = None


def _build_default_runtime(log_path: Path | None) -> HardwareRuntime:
    target_mode = os.getenv("TFG_TARGET_MODE", "SIMULATION").strip().upper()
    if target_mode in HARDWARE_PROFILE_MODES:
        return UnitreeRealRuntime()
    if target_mode not in {"", "SIMULATION"}:
        raise RuntimeError(f"TFG_TARGET_MODE no soportado: {target_mode}")
    from mock_hw import MockHardwareRuntime

    return MockHardwareRuntime(log_path=log_path)


class TaskManager:
    def __init__(
        self,
        *,
        safety_supervisor: SafetySupervisor | None = None,
        hardware_runtime: HardwareRuntime | None = None,
        log_path: Path | None = None,
    ) -> None:
        self.safety_supervisor = safety_supervisor or SafetySupervisor()
        self.hardware_runtime = hardware_runtime or _build_default_runtime(log_path)
        self.state = "idle"
        self.last_outcome: CommandOutcome | None = None

    def handle_command(
        self, command: HighLevelCommand, *, auto_confirm: bool = False
    ) -> CommandOutcome:
        state_before = self.state
        decision = self.safety_supervisor.evaluate(command)

        if not decision.allowed:
            outcome = CommandOutcome(
                accepted=False,
                executed=False,
                requires_confirmation=False,
                state_before=state_before,
                state_after=self.state,
                safety=decision,
            )
            self.last_outcome = outcome
            return outcome

        if decision.requires_confirmation and not auto_confirm:
            self.state = "awaiting_confirmation"
            outcome = CommandOutcome(
                accepted=False,
                executed=False,
                requires_confirmation=True,
                state_before=state_before,
                state_after=self.state,
                safety=decision,
            )
            self.last_outcome = outcome
            return outcome

        self.state = "executing"
        try:
            execution = self.hardware_runtime.execute(command)
            self.state = "idle"
        except RuntimeError as exc:
            self.state = "safe_blocked"
            outcome = CommandOutcome(
                accepted=False,
                executed=False,
                requires_confirmation=False,
                state_before=state_before,
                state_after=self.state,
                safety=decision,
                execution={"error": str(exc), "runtime": "hardware_strategy"},
            )
            self.last_outcome = outcome
            return outcome

        outcome = CommandOutcome(
            accepted=True,
            executed=True,
            requires_confirmation=False,
            state_before=state_before,
            state_after=self.state,
            safety=decision,
            execution=execution,
        )
        self.last_outcome = outcome
        return outcome

    def snapshot(self) -> dict[str, object]:
        return {
            "state": self.state,
            "last_outcome": (
                _dump_model(self.last_outcome) if self.last_outcome else None
            ),
            "hardware": self.hardware_runtime.snapshot(),
        }
