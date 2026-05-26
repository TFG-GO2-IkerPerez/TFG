from __future__ import annotations

from typing import Protocol

from intent_parser import CommandAction, HighLevelCommand


class IPlatformRuntime(Protocol):
    def execute_locomotion_gait(self, gait: str, parameters: dict[str, object]) -> dict[str, object]: ...

    def set_arm_joint_positions(self, joints: dict[str, float]) -> dict[str, object]: ...

    def trigger_emergency_stop(self) -> dict[str, object]: ...


class HardwareRuntime(IPlatformRuntime, Protocol):
    def execute(self, command: HighLevelCommand) -> dict[str, object]: ...

    def snapshot(self) -> dict[str, object]: ...


class UnitreeRealRuntime:
    """Guarded production strategy placeholder.

    The class makes the sim-to-real injection point explicit without publishing
    to a shared Go2/D1 until the real topic/service contract is validated.
    """

    def execute_locomotion_gait(self, gait: str, parameters: dict[str, object]) -> dict[str, object]:
        raise RuntimeError(
            f"TFG_TARGET_MODE=HARDWARE seleccionado, pero UnitreeRealRuntime aun no tiene "
            f"contrato hardware validado para gait={gait!r}."
        )

    def set_arm_joint_positions(self, joints: dict[str, float]) -> dict[str, object]:
        raise RuntimeError(
            "TFG_TARGET_MODE=HARDWARE seleccionado, pero la interfaz D1/MoveIt real "
            "aun no esta validada."
        )

    def trigger_emergency_stop(self) -> dict[str, object]:
        return {
            "mode": "hardware",
            "adapter_hint": "unitree_safe_stop_pending_validation",
            "hardware_command_sent": False,
        }

    def execute(self, command: HighLevelCommand) -> dict[str, object]:
        if command.action == CommandAction.STOP:
            return self.trigger_emergency_stop()
        if command.action == CommandAction.REPORT_STATUS:
            return self.snapshot()
        if command.target.value == "arm":
            return self.set_arm_joint_positions({})
        return self.execute_locomotion_gait(command.action.value, command.parameters)

    def snapshot(self) -> dict[str, object]:
        return {
            "mode": "hardware",
            "status": "PENDING_REAL_UNITREE_D1_CONTRACT",
            "hardware_command_sent": False,
        }
