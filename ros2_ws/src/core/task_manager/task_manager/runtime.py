from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from intent_parser import CommandAction, HighLevelCommand

HARDWARE_PROFILE_MODES = {
    "HARDWARE",
    "HARDWARE_SAFE_LAB",
    "HARDWARE_MICRO_LAB",
    "HARDWARE_MAPPED_LAB",
    "HARDWARE_ARM_LAB",
    "HARDWARE_FULL_LAB",
}
GO2_BRIDGE_TOPIC = "/tfg/go2/high_level_command"
GO2_BRIDGE_MSG_TYPE = "std_msgs/msg/String"
REQUIRED_SUPERVISED_GATE_IDS = {
    "vendor_control_contract_reviewed",
    "physical_stop_path_validated",
    "rosbag_observability_active",
    "clear_micro_area_marked",
    "professor_present",
}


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
    """Gated production strategy for the Go2/D1 path.

    The runtime is no longer a hard-coded stub: it can accept real
    hardware commands when the safety profile has explicitly enabled them.
    By default it writes every command to an audit log. A supervised lab session
    may switch the transport to a ROS2 topic without changing the voice parser,
    dialogue graph or TaskManager.
    """

    def __init__(
        self,
        *,
        command_transport: str | None = None,
        audit_log_path: Path | None = None,
        command_topic: str | None = None,
        command_msg_type: str | None = None,
    ) -> None:
        raw_target_mode = os.getenv("TFG_TARGET_MODE", "SIMULATION").strip().upper()
        self.real_full_enabled = (
            _env_flag("TFG_GO2_REAL_FULL_ENABLE")
            or raw_target_mode == "HARDWARE_FULL_LAB"
        )
        self.real_motion_enabled = _env_flag(
            "TFG_GO2_REAL_MOTION_ENABLE"
        ) or raw_target_mode in {"HARDWARE_MICRO_LAB", "HARDWARE_FULL_LAB"}
        self.real_navigation_enabled = _env_flag(
            "TFG_GO2_REAL_NAV_ENABLE"
        ) or raw_target_mode in {"HARDWARE_MAPPED_LAB", "HARDWARE_FULL_LAB"}
        self.real_arm_enabled = _env_flag(
            "TFG_GO2_REAL_ARM_ENABLE"
        ) or raw_target_mode in {"HARDWARE_ARM_LAB", "HARDWARE_FULL_LAB"}
        self.command_transport = (
            command_transport or os.getenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
        ).strip()
        self.command_topic = command_topic or os.getenv(
            "TFG_GO2_COMMAND_TOPIC", GO2_BRIDGE_TOPIC
        )
        self.command_msg_type = command_msg_type or os.getenv(
            "TFG_GO2_COMMAND_MSG_TYPE", GO2_BRIDGE_MSG_TYPE
        )
        self.supervised_publish_enabled = _env_flag(
            "TFG_GO2_ALLOW_SUPERVISED_PUBLISH"
        )
        raw_gate_report_path = os.getenv("TFG_GO2_GATE_REPORT_PATH", "").strip()
        self.gate_report_path = (
            Path(raw_gate_report_path).expanduser().resolve()
            if raw_gate_report_path
            else None
        )
        repo_root = _find_repo_root()
        self.audit_log_path = (
            audit_log_path
            or Path(
                os.getenv(
                    "TFG_GO2_COMMAND_AUDIT_LOG",
                    str(repo_root / "var" / "go2_real_commands" / "commands.jsonl"),
                )
            ).expanduser()
        )

    def execute_locomotion_gait(
        self, gait: str, parameters: dict[str, object]
    ) -> dict[str, object]:
        if not (
            self.real_motion_enabled
            or self.real_navigation_enabled
            or self.real_full_enabled
        ):
            raise RuntimeError(
                "Movimiento Go2 real no habilitado. Activa TFG_GO2_REAL_MOTION_ENABLE=1 "
                "para micro-movimientos o TFG_GO2_REAL_NAV_ENABLE=1 para navegacion "
                "tras validar parada, zona fisica y contrato Unitree."
            )
        return self._emit_command(
            category="locomotion",
            action=gait,
            target="base",
            parameters=parameters,
        )

    def set_arm_joint_positions(self, joints: dict[str, float]) -> dict[str, object]:
        if not (self.real_arm_enabled or self.real_full_enabled):
            raise RuntimeError(
                "Brazo D1 real no habilitado. Activa TFG_GO2_REAL_ARM_ENABLE=1 "
                "solo tras validar D1/MoveIt, parada y zona fisica."
            )
        return self._emit_command(
            category="arm",
            action="set_arm_joint_positions",
            target="arm",
            parameters={"joints": joints},
        )

    def trigger_emergency_stop(self) -> dict[str, object]:
        return self._emit_command(
            category="safety",
            action="stop",
            target="system",
            parameters={"zero_motion": True, "clear_queue": True},
            allow_when_not_armed=True,
        )

    def take_snapshot(self, camera: str = "front") -> dict[str, object]:
        return self._emit_command(
            category="vision",
            action="take_snapshot",
            target="vision",
            parameters={
                "camera": camera,
                "expected_topics": ["/go2/front_camera/image_raw", "/image_raw"],
            },
            allow_when_not_armed=True,
        )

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
            "status": self._status_label(),
            "hardware_command_sent": False,
            "command_transport": self.command_transport,
            "command_topic": self.command_topic,
            "command_msg_type": self.command_msg_type,
            "audit_log_path": str(self.audit_log_path),
            "supervised_publish_gate": self._supervised_publish_gate_status(),
            "real_motion_enabled": self.real_motion_enabled,
            "real_micro_motion_enabled": self.real_motion_enabled,
            "real_navigation_enabled": self.real_navigation_enabled,
            "real_arm_enabled": self.real_arm_enabled,
            "real_full_enabled": self.real_full_enabled,
            "allowed_without_motion": [
                "report_status",
                "take_snapshot",
                "stop",
                "emergency_abort_to_safe_zone_as_stop_only",
            ],
        }

    def _emit_command(
        self,
        *,
        category: str,
        action: str,
        target: str,
        parameters: dict[str, object],
        allow_when_not_armed: bool = False,
    ) -> dict[str, object]:
        if not allow_when_not_armed and not self._any_real_control_enabled():
            raise RuntimeError(
                "Runtime hardware recibido sin perfil real habilitado. "
                "La politica de seguridad deberia haber bloqueado esta accion."
            )

        record = {
            "schema": "tfg.go2.real_command.v1",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "mode": "hardware",
            "category": category,
            "action": action,
            "target": target,
            "parameters": parameters,
            "transport": self.command_transport,
            "topic": self.command_topic,
            "msg_type": self.command_msg_type,
            "armed_flags": {
                "motion": self.real_motion_enabled,
                "navigation": self.real_navigation_enabled,
                "arm": self.real_arm_enabled,
                "full": self.real_full_enabled,
            },
        }
        self._append_audit_record(record)

        if self.command_transport == "audit_log":
            return {
                **record,
                "adapter_hint": "go2_audited_command_ready",
                "adapter_command_accepted": True,
                "hardware_command_sent": False,
                "reason": (
                    "Comando aceptado por el perfil hardware y registrado. "
                    "Para publicarlo a ROS2, usar TFG_GO2_COMMAND_TRANSPORT=ros2_topic."
                ),
            }
        if self.command_transport == "ros2_topic":
            self._publish_ros2_string(record)
            return {
                **record,
                "adapter_hint": "go2_ros2_string_command_published",
                "adapter_command_accepted": True,
                "hardware_command_sent": True,
            }
        raise RuntimeError(
            "TFG_GO2_COMMAND_TRANSPORT no soportado. Usa audit_log o ros2_topic."
        )

    def _append_audit_record(self, record: dict[str, object]) -> None:
        self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.audit_log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True))
            handle.write("\n")

    def _publish_ros2_string(self, record: dict[str, object]) -> None:
        self._require_supervised_publish_gate()
        if self.command_msg_type != GO2_BRIDGE_MSG_TYPE:
            raise RuntimeError(
                "Solo se soporta publicacion generica std_msgs/msg/String desde "
                "UnitreeRealRuntime. Un bridge Unitree especifico debe consumir "
                "ese JSON o definir otro runtime concreto."
            )
        payload = json.dumps(record, ensure_ascii=False, sort_keys=True)
        subprocess.run(
            [
                "ros2",
                "topic",
                "pub",
                "--once",
                self.command_topic,
                self.command_msg_type,
                json.dumps({"data": payload}, ensure_ascii=False),
            ],
            check=True,
            timeout=float(os.getenv("TFG_GO2_COMMAND_TIMEOUT_SECONDS", "5")),
        )

    def _require_supervised_publish_gate(self) -> None:
        status = self._supervised_publish_gate_status()
        if not status["allowed"]:
            raise RuntimeError(
                "Publicacion ROS2 Go2 bloqueada por gate supervisado: "
                f"{status['reason']}"
            )

    def _supervised_publish_gate_status(self) -> dict[str, object]:
        if self.command_transport != "ros2_topic":
            return {
                "allowed": False,
                "required": False,
                "reason": "El transporte audit_log no publica ROS2.",
                "report_path": str(self.gate_report_path or ""),
            }
        if not self.supervised_publish_enabled:
            return {
                "allowed": False,
                "required": True,
                "reason": "Falta TFG_GO2_ALLOW_SUPERVISED_PUBLISH=1.",
                "report_path": str(self.gate_report_path or ""),
            }
        if self.command_topic != GO2_BRIDGE_TOPIC:
            return {
                "allowed": False,
                "required": True,
                "reason": (
                    f"TFG_GO2_COMMAND_TOPIC debe ser el bridge fijo {GO2_BRIDGE_TOPIC}; "
                    "no se permiten topics vendor directos."
                ),
                "report_path": str(self.gate_report_path or ""),
            }
        if not self.gate_report_path or not self.gate_report_path.is_file():
            return {
                "allowed": False,
                "required": True,
                "reason": "Falta TFG_GO2_GATE_REPORT_PATH con informe presencial existente.",
                "report_path": str(self.gate_report_path or ""),
            }
        try:
            report = json.loads(self.gate_report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return {
                "allowed": False,
                "required": True,
                "reason": f"No se pudo leer el informe presencial: {exc}.",
                "report_path": str(self.gate_report_path),
            }
        if (
            report.get("version") != "2026.05.go2-gate-report-v1"
            or report.get("activation_effect") != "none"
            or report.get("control_publish_remains_disabled") is not True
        ):
            return {
                "allowed": False,
                "required": True,
                "reason": "El informe presencial no cumple el contrato append-only esperado.",
                "report_path": str(self.gate_report_path),
            }
        gates = {
            str(item.get("id")): str(item.get("status"))
            for item in report.get("gates", [])
            if isinstance(item, dict)
        }
        missing = sorted(
            gate_id
            for gate_id in REQUIRED_SUPERVISED_GATE_IDS
            if gates.get(gate_id) != "PASS"
        )
        if report.get("all_required_evidence_passed") is not True or missing:
            return {
                "allowed": False,
                "required": True,
                "reason": f"Gates presenciales incompletos: {missing}.",
                "report_path": str(self.gate_report_path),
            }
        return {
            "allowed": True,
            "required": True,
            "reason": "Flag supervisado e informe presencial completo validados.",
            "report_path": str(self.gate_report_path),
        }

    def _any_real_control_enabled(self) -> bool:
        return (
            self.real_motion_enabled
            or self.real_navigation_enabled
            or self.real_arm_enabled
            or self.real_full_enabled
        )

    def _status_label(self) -> str:
        if self.real_full_enabled:
            return "HARDWARE_FULL_LAB_ARMED"
        if self.real_navigation_enabled:
            return "HARDWARE_MAPPED_LAB_ARMED"
        if self.real_arm_enabled:
            return "HARDWARE_ARM_LAB_ARMED"
        if self.real_motion_enabled:
            return "HARDWARE_MICRO_LAB_ARMED"
        return "HARDWARE_SAFE_LAB_READ_ONLY"


def _env_flag(name: str) -> bool:
    return os.getenv(name, "0").strip().lower() in {"1", "true", "yes", "on"}


def _find_repo_root() -> Path:
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "config" / "hri" / "proactive_assistant_graph.json").exists():
            return parent
    return Path(os.getenv("TFG_REPO_ROOT", Path.cwd())).resolve()
