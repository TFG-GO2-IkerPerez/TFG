from __future__ import annotations

from typing import Protocol

from intent_parser import CommandAction, HighLevelCommand


class IPlatformRuntime(Protocol):
    def execute_locomotion_gait(
        self, gait: str, parameters: dict[str, object]
    ) -> dict[str, object]: ...

    def set_arm_joint_positions(
        self, joints: dict[str, float]
    ) -> dict[str, object]: ...

    def trigger_emergency_stop(self) -> dict[str, object]: ...


class HardwareRuntime(IPlatformRuntime, Protocol):
    def execute(self, command: HighLevelCommand) -> dict[str, object]: ...

    def snapshot(self) -> dict[str, object]: ...


class UnitreeRealRuntime:
    """Guarded production strategy placeholder.

    The class makes the sim-to-real injection point explicit without publishing
    to a shared Go2/D1 until the real topic/service contract is validated.
    """

    def execute_locomotion_gait(
        self, gait: str, parameters: dict[str, object]
    ) -> dict[str, object]:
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
            "safe_zone_navigation_started": False,
            "reason": "Modo laboratorio seguro: no se publica movimiento real hasta validar el contrato Unitree.",
        }

    def take_snapshot(self, camera: str = "front") -> dict[str, object]:
        return {
            "mode": "hardware",
            "adapter_hint": "camera_snapshot_read_only",
            "camera": camera,
            "hardware_command_sent": False,
            "expected_topics": [
                "/go2/front_camera/image_raw",
                "/image_raw",
            ],
            "reason": (
                "La captura real se hace desde el bridge/visor de camara del host, "
                "no desde el runtime de movimiento."
            ),
        }

    def execute(self, command: HighLevelCommand) -> dict[str, object]:
        if command.action in {
            CommandAction.STOP,
            CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE,
        }:
            return self.trigger_emergency_stop()
        if command.action == CommandAction.REPORT_STATUS:
            return self.snapshot()
        if command.action == CommandAction.TAKE_SNAPSHOT:
            return self.take_snapshot(str(command.parameters.get("camera", "front")))
        if command.target.value == "arm":
            return self.set_arm_joint_positions({})
        return self.execute_locomotion_gait(command.action.value, command.parameters)

    def snapshot(self) -> dict[str, object]:
        return {
            "mode": "hardware",
            "status": "SAFE_LAB_LOCKED",
            "hardware_command_sent": False,
            "real_motion_enabled": False,
            "allowed_without_motion": [
                "report_status",
                "take_snapshot",
                "stop",
                "emergency_abort_to_safe_zone_as_stop_only",
            ],
        }
