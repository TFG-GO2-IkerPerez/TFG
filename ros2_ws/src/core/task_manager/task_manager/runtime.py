from __future__ import annotations

import json
import math
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Protocol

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
    "supervisor_present",
}
TARGET_MODE_TO_CONTRACT_PROFILE = {
    "HARDWARE": "HARDWARE_SAFE_LAB",
    "HARDWARE_SAFE_LAB": "HARDWARE_SAFE_LAB",
    "HARDWARE_MICRO_LAB": "HARDWARE_MICRO_LAB",
    "HARDWARE_MAPPED_LAB": "HARDWARE_MAPPED_LAB",
    "HARDWARE_ARM_LAB": "HARDWARE_ARM_LAB",
    "HARDWARE_FULL_LAB": "HARDWARE_FULL_LAB",
}

# Nombre de api Sport Mode al que se enruta SIEMPRE cualquier parada. La parada
# fiable del Go2 es StopMove, NUNCA Move(0,0,0) (Sport Mode puede ignorar un Move
# de modulo cero). El runtime decide por NOMBRE; el api_id es solo metadato para
# el bridge y se trata como dato a verificar contra el robot real.
GO2_STOP_API_NAME = "StopMove"
GO2_MOVE_API_NAME = "Move"
# Nombres de gait/accion que significan "parar / velocidad cero" y deben mapear a
# StopMove aunque vengan por la rama de locomocion.
GO2_STOP_LIKE_ACTIONS = {
    "stop",
    "parar",
    "para",
    "detente",
    "quieto",
    "halt",
    "freeze",
    "emergency_stop",
    "emergency_abort_to_safe_zone",
    "stop_move",
    "stopmove",
}
# Categorias de comando que son acciones Sport Mode de la base (cuadrupedo) y, por
# tanto, pasan por routing StopMove/Move + allowlist + freshness. El brazo D1 y la
# vision tienen su propio contrato y no usan api_id de Sport Mode.
GO2_SPORT_CATEGORIES = {"locomotion", "safety"}
GO2_NAVIGATION_ACTIONS = {
    "approach_marker",
    "approach_object",
    "go_to_pose",
    "navigate",
    "navigate_to",
    "return_home",
}
# Umbral por debajo del cual un vector de velocidad se considera "cero" y se enruta
# a StopMove en lugar de Move.
GO2_ZERO_VELOCITY_EPS = 1e-3

# Contrato del brazo D1: acciones cuyo efecto fisico es del brazo/pinza, no de la
# base cuadrupeda. Cada una debe conservar su accion concreta y sus parametros en
# el envelope de auditoria para que un bridge D1 real pueda distinguirlas (no
# colapsarlas en un unico "set_arm_joint_positions"). El parser enruta gripper y
# postura con target="arm", pero pick_marker_object con target="task"; por eso el
# contrato del brazo se identifica por accion ademas de por target. Este conjunto
# refleja exactamente el que el SafetySupervisor trata como brazo (gate
# real_arm_enabled/real_full_enabled + doble confirmacion humana).
GO2_ARM_ACTIONS = {
    CommandAction.ARM_READY.value,
    CommandAction.ARM_STOW.value,
    CommandAction.GRIPPER_OPEN.value,
    CommandAction.GRIPPER_CLOSE.value,
    CommandAction.PICK_MARKER_OBJECT.value,
    CommandAction.GRASP_OBJECT.value,
    CommandAction.PRESS_BUTTON.value,
}

# Allowlist de respaldo embebida: refleja config/go2/action_allowlist.yaml para que
# el runtime sea resiliente si el fichero no esta desplegado. El YAML, si existe,
# tiene prioridad. Mantener ambos en sincronia.
_DEFAULT_ACTION_ALLOWLIST: dict[str, object] = {
    "version": "builtin-fallback",
    "command_set": {
        "id": "go2_sport_mode_2026_06",
        "verify_on_robot": True,
        "api_ids": {"StopMove": 1003, "Move": 1008},
    },
    "gait_to_api": {
        "stop": "StopMove",
        "emergency_stop": "StopMove",
        "move": "Move",
        "move_forward": "Move",
        "move_backward": "Move",
        "turn_left": "Move",
        "turn_right": "Move",
        "navigate": "Move",
    },
    "hard_blocked": [
        "FrontFlip",
        "BackFlip",
        "LeftFlip",
        "RightFlip",
        "FrontJump",
        "FrontPounce",
        "Handstand",
        "Bound",
        "MoonWalk",
        "Dance1",
        "Dance2",
        "Hello",
        "Stretch",
        "Scrape",
        "WiggleHips",
        "FingerHeart",
        "Pose",
    ],
    "profiles": {
        "safe_lab": {
            "allow": ["StopMove"],
            "confirm": [],
            "caps": {
                "linear_m_s_max": 0.0,
                "lateral_m_s_max": 0.0,
                "angular_rad_s_max": 0.0,
            },
        },
        "micro_lab": {
            "allow": [
                "StopMove",
                "Move",
                "BalanceStand",
                "StandUp",
                "StandDown",
                "RecoveryStand",
                "Damp",
            ],
            "confirm": ["RecoveryStand", "StandDown"],
            "caps": {
                "linear_m_s_max": 0.12,
                "lateral_m_s_max": 0.08,
                "angular_rad_s_max": 0.25,
            },
        },
        "mapped_lab": {
            "allow": [
                "StopMove",
                "Move",
                "BalanceStand",
                "StandUp",
                "StandDown",
                "RecoveryStand",
                "Damp",
            ],
            "confirm": ["RecoveryStand", "StandDown"],
            "caps": {
                "linear_m_s_max": 0.5,
                "lateral_m_s_max": 0.3,
                "angular_rad_s_max": 0.6,
            },
        },
        "full_lab": {
            "allow": [
                "StopMove",
                "Move",
                "BalanceStand",
                "StandUp",
                "StandDown",
                "RecoveryStand",
                "Damp",
            ],
            "confirm": ["RecoveryStand", "StandDown"],
            "caps": {
                "linear_m_s_max": 0.8,
                "lateral_m_s_max": 0.4,
                "angular_rad_s_max": 1.0,
            },
        },
    },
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
        action_allowlist: dict[str, object] | None = None,
        action_allowlist_path: Path | None = None,
        adapter_contract_path: Path | None = None,
        odom_freshness_provider: Callable[[], float | None] | None = None,
        odom_pose_provider: Callable[[], tuple[float, float] | None] | None = None,
        motion_safety_gate: object | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        raw_target_mode = os.getenv("TFG_TARGET_MODE", "SIMULATION").strip().upper()
        self.target_mode = raw_target_mode
        explicit_safe_profile = raw_target_mode == "HARDWARE_SAFE_LAB"
        self.real_full_enabled = not explicit_safe_profile and (
            _env_flag("TFG_GO2_REAL_FULL_ENABLE")
            or raw_target_mode == "HARDWARE_FULL_LAB"
        )
        self.real_motion_enabled = not explicit_safe_profile and (
            _env_flag("TFG_GO2_REAL_MOTION_ENABLE")
            or raw_target_mode in {"HARDWARE_MICRO_LAB", "HARDWARE_FULL_LAB"}
        )
        self.real_navigation_enabled = not explicit_safe_profile and (
            _env_flag("TFG_GO2_REAL_NAV_ENABLE")
            or raw_target_mode in {"HARDWARE_MAPPED_LAB", "HARDWARE_FULL_LAB"}
        )
        self.real_arm_enabled = not explicit_safe_profile and (
            _env_flag("TFG_GO2_REAL_ARM_ENABLE")
            or raw_target_mode in {"HARDWARE_ARM_LAB", "HARDWARE_FULL_LAB"}
        )
        # Inmutable tras construir: el dedupe de StopMove modela el envio fisico y
        # asume un transporte fijo por instancia. Permitir mutarlo despues podria
        # hacer que una primera parada fisica se suprimiera por una ventana ya
        # consumida en modo audit_log. Por eso es propiedad de solo lectura.
        self._command_transport = (
            command_transport or os.getenv("TFG_GO2_COMMAND_TRANSPORT", "audit_log")
        ).strip()
        self.command_topic = command_topic or os.getenv(
            "TFG_GO2_COMMAND_TOPIC", GO2_BRIDGE_TOPIC
        )
        self.command_msg_type = command_msg_type or os.getenv(
            "TFG_GO2_COMMAND_MSG_TYPE", GO2_BRIDGE_MSG_TYPE
        )
        self.supervised_publish_enabled = _env_flag("TFG_GO2_ALLOW_SUPERVISED_PUBLISH")
        raw_gate_report_path = os.getenv("TFG_GO2_GATE_REPORT_PATH", "").strip()
        self.gate_report_path = (
            Path(raw_gate_report_path).expanduser().resolve()
            if raw_gate_report_path
            else None
        )
        repo_root = _find_repo_root()
        self.adapter_contract_path = (
            Path(adapter_contract_path).expanduser().resolve()
            if adapter_contract_path is not None
            else repo_root / "config" / "lab" / "go2_real_adapter_contract.json"
        )
        self.adapter_contract = _load_json_object(self.adapter_contract_path)
        self.audit_log_path = (
            audit_log_path
            or Path(
                os.getenv(
                    "TFG_GO2_COMMAND_AUDIT_LOG",
                    str(repo_root / "var" / "go2_real_commands" / "commands.jsonl"),
                )
            ).expanduser()
        )

        # --- Blindaje de movimiento real (StopMove routing + allowlist + dedupe
        #     + freshness). Toda la logica es pura/inyectable para validarse
        #     offline; los gates de freshness estan OFF por defecto y solo se
        #     arman en laboratorio con un proveedor de odometria real. ---
        raw_allowlist_path = (
            str(action_allowlist_path)
            if action_allowlist_path is not None
            else os.getenv("TFG_GO2_ACTION_ALLOWLIST_PATH", "").strip()
        )
        self.action_allowlist_path = (
            Path(raw_allowlist_path).expanduser()
            if raw_allowlist_path
            else (repo_root / "config" / "go2" / "action_allowlist.yaml")
        )
        self.action_allowlist = (
            action_allowlist
            if action_allowlist is not None
            else _load_action_allowlist(self.action_allowlist_path)
        )

        self.require_fresh_odom = _env_flag("TFG_GO2_REQUIRE_FRESH_ODOM")
        self.odom_max_age_s = _env_float("TFG_GO2_ODOM_MAX_AGE_S", 0.5)
        self._odom_freshness_provider = odom_freshness_provider
        self._odom_pose_provider = odom_pose_provider
        self.motion_safety_gate = motion_safety_gate
        self.stopmove_dedupe_window_s = _env_float("TFG_GO2_STOPMOVE_DEDUPE_S", 1.0)
        self._clock = clock or time.monotonic
        self._last_stopmove_send_monotonic: float | None = None

    @property
    def command_transport(self) -> str:
        """Transporte fijado en construccion (solo lectura). Ver _command_transport."""
        return self._command_transport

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

    def execute_relative_move(
        self,
        dx_m: float,
        dy_m: float,
        dyaw_rad: float,
    ) -> dict[str, object]:
        """Movimiento relativo seguro (dx adelante+, dy izquierda+, dyaw ccw+).

        Aplica limites duros de desplazamiento por perfil (clamp, no sorpresa),
        sintetiza un vector de velocidad capado en la direccion del movimiento y
        delega en el mismo camino que la locomocion: routing StopMove/Move,
        allowlist, gate de freshness y dedupe. Un desplazamiento clampado a ~0 se
        enruta a StopMove (el robot permanece quieto), nunca a Move(0,0,0). El
        envelope marca `bounded`/`stop_after` para que el bridge frene al final.
        """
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

        profile = self._allowlist_profile(self._active_allowlist_profile())
        limits = profile.get("relative_limits", {}) if isinstance(profile, dict) else {}
        fwd_max = float(limits.get("forward_m_max", 0.0))
        bwd_max = float(limits.get("backward_m_max", 0.0))
        lat_max = float(limits.get("lateral_m_max", 0.0))
        turn_max = float(limits.get("turn_rad_max", 0.0))

        cdx = min(dx_m, fwd_max) if dx_m >= 0 else max(dx_m, -bwd_max)
        cdy = max(-lat_max, min(dy_m, lat_max))
        cdyaw = max(-turn_max, min(dyaw_rad, turn_max))
        clamped = (cdx, cdy, cdyaw) != (dx_m, dy_m, dyaw_rad)

        caps = profile.get("caps", {}) if isinstance(profile, dict) else {}
        lin = float(caps.get("linear_m_s_max", 0.0))
        lat = float(caps.get("lateral_m_s_max", 0.0))
        ang = float(caps.get("angular_rad_s_max", 0.0))
        vx = (lin if cdx > 0 else -lin) if abs(cdx) >= GO2_ZERO_VELOCITY_EPS else 0.0
        vy = (lat if cdy > 0 else -lat) if abs(cdy) >= GO2_ZERO_VELOCITY_EPS else 0.0
        vyaw = (
            (ang if cdyaw > 0 else -ang) if abs(cdyaw) >= GO2_ZERO_VELOCITY_EPS else 0.0
        )

        return self._emit_command(
            category="locomotion",
            action="move_relative",
            target="base",
            parameters={
                "dx_m": cdx,
                "dy_m": cdy,
                "dyaw_rad": cdyaw,
                "vx": vx,
                "vy": vy,
                "vyaw": vyaw,
                "bounded": True,
                "stop_after": True,
                "requested": {"dx_m": dx_m, "dy_m": dy_m, "dyaw_rad": dyaw_rad},
                "clamped_to_profile_limits": clamped,
            },
        )

    def execute_environment_scan(
        self, parameters: dict[str, object] | None = None
    ) -> dict[str, object]:
        """Escaneo 360 acotado para descubrir objetos antes de interactuar.

        En robot real `explore_environment` no debe degradar a un Move generico:
        representa una rotacion en sitio por segmentos, con parada entre tramos y
        expectativa explicita de percepcion. El bridge real sigue consumiendo un
        envelope Sport Mode `Move`, pero recibe suficientes metadatos para ejecutar
        una secuencia cerrada y frenada, no un giro indefinido.
        """
        if not (
            self.real_motion_enabled
            or self.real_navigation_enabled
            or self.real_full_enabled
        ):
            raise RuntimeError(
                "Escaneo 360 Go2 real no habilitado. Usa HARDWARE_MICRO_LAB "
                "o activa TFG_GO2_REAL_MOTION_ENABLE=1 tras validar zona libre, "
                "parada fisica y supervision."
            )

        requested = dict(parameters) if parameters else {}
        profile_key = self._active_allowlist_profile()
        profile = self._allowlist_profile(profile_key)
        caps = profile.get("caps", {}) if isinstance(profile, dict) else {}
        relative_limits = (
            profile.get("relative_limits", {}) if isinstance(profile, dict) else {}
        )

        angular_cap = float(caps.get("angular_rad_s_max", 0.0))
        turn_limit = float(relative_limits.get("turn_rad_max", 0.0))
        if angular_cap <= GO2_ZERO_VELOCITY_EPS or turn_limit <= GO2_ZERO_VELOCITY_EPS:
            raise RuntimeError(
                f"El perfil '{profile_key}' no permite giro real suficiente para "
                "un escaneo 360. Solo se permite StopMove."
            )

        total_yaw_rad = abs(float(requested.get("total_yaw_rad", math.tau)))
        total_yaw_rad = max(min(total_yaw_rad, math.tau), math.radians(15.0))
        min_segments = max(1, math.ceil(total_yaw_rad / turn_limit))
        requested_segments = int(requested.get("segment_count", min_segments))
        segment_count = min(max(requested_segments, min_segments), 48)
        segment_yaw_rad = total_yaw_rad / segment_count

        raw_direction = str(requested.get("direction", "ccw")).strip().lower()
        direction = -1.0 if raw_direction in {"cw", "clockwise", "derecha"} else 1.0
        raw_speed = abs(float(requested.get("angular_speed_rad_s", angular_cap)))
        angular_speed = max(min(raw_speed, angular_cap), min(angular_cap, 0.05))
        dwell_after_segment_s = max(
            0.0, float(requested.get("dwell_after_segment_s", 0.25))
        )
        segment_duration_s = segment_yaw_rad / angular_speed
        total_duration_s_max = segment_count * (
            segment_duration_s + dwell_after_segment_s
        )

        return self._emit_command(
            category="locomotion",
            action=CommandAction.EXPLORE_ENVIRONMENT.value,
            target="base",
            parameters={
                "scan_pattern": "in_place_360",
                "total_yaw_rad": round(direction * total_yaw_rad, 6),
                "absolute_total_yaw_rad": round(total_yaw_rad, 6),
                "segment_count": segment_count,
                "segment_yaw_rad": round(direction * segment_yaw_rad, 6),
                "angular_speed_rad_s": round(direction * angular_speed, 6),
                "vx": 0.0,
                "vy": 0.0,
                "vyaw": round(direction * angular_speed, 6),
                "segment_duration_s": round(segment_duration_s, 3),
                "dwell_after_segment_s": round(dwell_after_segment_s, 3),
                "total_duration_s_max": round(total_duration_s_max, 3),
                "bounded": True,
                "stop_after": True,
                "stop_after_each_segment": True,
                "perception_expected": True,
                "inventory_topic": "/tfg/perception/inventory",
                "requested": requested,
                "profile": profile_key,
            },
        )

    def execute_arm_action(
        self,
        action: str,
        parameters: dict[str, object] | None = None,
    ) -> dict[str, object]:
        """Contrato de comando del brazo D1 real.

        Conserva la accion concreta (arm_ready, arm_stow, gripper_open,
        gripper_close, pick_marker_object o un set de articulaciones explicito) y
        sus parametros en el envelope de auditoria, en vez de colapsarlas todas en
        "set_arm_joint_positions" con parametros vacios. Asi un bridge D1 real
        puede distinguir gripper_open de arm_stow y leer los parametros de la
        tarea (p. ej. marker_id en un pick).

        El gating de seguridad se mantiene: aqui se exige que el perfil de brazo
        este armado (real_arm_enabled/real_full_enabled); la doble confirmacion
        humana la exige el SafetySupervisor aguas arriba, antes de llegar al
        runtime. El brazo conserva su contrato propio (category="arm") y no pasa
        por el routing Sport Mode StopMove/Move de la base.
        """
        if not (self.real_arm_enabled or self.real_full_enabled):
            raise RuntimeError(
                "Brazo D1 real no habilitado. Activa TFG_GO2_REAL_ARM_ENABLE=1 "
                "solo tras validar D1/MoveIt, parada y zona fisica."
            )
        return self._emit_command(
            category="arm",
            action=str(action),
            target="arm",
            parameters=dict(parameters) if parameters else {},
        )

    def set_arm_joint_positions(self, joints: dict[str, float]) -> dict[str, object]:
        """Comando de bajo nivel de articulaciones (firma del Protocol).

        El dispatch de alto nivel (execute) usa execute_arm_action para conservar
        la accion concreta; este metodo cubre el caso de articulaciones explicitas
        y delega en el mismo contrato de brazo.
        """
        return self.execute_arm_action("set_arm_joint_positions", {"joints": joints})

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
        if command.action == CommandAction.EXPLORE_ENVIRONMENT:
            return self.execute_environment_scan(command.parameters)
        if command.target.value == "arm" or command.action.value in GO2_ARM_ACTIONS:
            # Path del brazo D1: conserva la accion concreta y sus parametros en el
            # envelope (no se colapsa en set_arm_joint_positions({})). pick_marker_object
            # llega con target="task" pero es un comando de brazo, de ahi el chequeo
            # por accion ademas de por target.
            return self.execute_arm_action(
                command.action.value, dict(command.parameters)
            )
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
            "motion_safety": {
                "active_allowlist_profile": self._active_allowlist_profile(),
                "allowlist_version": str(
                    self.action_allowlist.get("version", "unknown")
                ),
                "allowlist_path": str(self.action_allowlist_path),
                "stop_routing": "stop/emergency/move~0 -> StopMove (nunca Move(0,0,0))",
                "stopmove_dedupe_window_s": self.stopmove_dedupe_window_s,
                "require_fresh_odom": self.require_fresh_odom,
                "odom_max_age_s": self.odom_max_age_s,
                "command_set_verify_on_robot": bool(
                    self.action_allowlist.get("command_set", {}).get(
                        "verify_on_robot", True
                    )
                    if isinstance(self.action_allowlist.get("command_set"), dict)
                    else True
                ),
                "live_gate_required_for_physical_motion": True,
                "live_gate": self._live_motion_gate_status(),
            },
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

        # Routing Sport Mode (StopMove/Move) + allowlist + freshness + dedupe.
        # Solo aplica a comandos de la base cuadrupeda; el brazo/vision conservan
        # su contrato. Puede lanzar RuntimeError si la accion esta bloqueada o si
        # falta odometria fresca para un movimiento.
        vendor_routing: dict[str, object] | None = None
        if category in GO2_SPORT_CATEGORIES:
            vendor_routing = self._resolve_vendor_routing(
                category=category, action=action, parameters=parameters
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
        if vendor_routing is not None:
            record["vendor_routing"] = vendor_routing
        self._append_audit_record(record)

        # Un StopMove ya enviado fisicamente hace < ventana de dedupe no se reenvia
        # (evita saturar el DataChannel WebRTC con 10 stops/s). Sigue auditado.
        suppress_physical_send = bool(
            vendor_routing is not None
            and vendor_routing.get("is_stop")
            and vendor_routing.get("deduplicated")
        )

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
            if suppress_physical_send:
                return {
                    **record,
                    "adapter_hint": "go2_stopmove_deduplicated",
                    "adapter_command_accepted": True,
                    "hardware_command_sent": False,
                    "reason": (
                        "StopMove deduplicado: ya se publico una parada hace menos "
                        f"de {self.stopmove_dedupe_window_s:g} s; el robot ya esta "
                        "frenando."
                    ),
                }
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

    def _resolve_vendor_routing(
        self,
        *,
        category: str,
        action: str,
        parameters: dict[str, object],
    ) -> dict[str, object]:
        """Decide el comando Sport Mode (StopMove vs Move/postura), aplica la
        allowlist del perfil activo, capa de velocidades y el gate de freshness.

        Lanza RuntimeError si la accion esta bloqueada por la allowlist o si se
        exige odometria fresca y no la hay. StopMove nunca se bloquea ni depende
        de la freshness: la parada debe poder ejecutarse siempre.
        """
        normalized = str(action).strip().lower()
        profile_key = self._active_allowlist_profile()
        profile = self._allowlist_profile(profile_key)
        gait_to_api = self.action_allowlist.get("gait_to_api", {})
        if not isinstance(gait_to_api, dict):
            gait_to_api = {}
        hard_blocked = {
            str(name) for name in self.action_allowlist.get("hard_blocked", [])
        }

        velocity = _extract_velocity(parameters)
        is_zero_velocity = (
            velocity is not None
            and max(abs(velocity[0]), abs(velocity[1]), abs(velocity[2]))
            < GO2_ZERO_VELOCITY_EPS
        )

        # Resolucion del nombre de api Sport Mode.
        if category == "safety" or normalized in GO2_STOP_LIKE_ACTIONS:
            api_name = GO2_STOP_API_NAME
        elif is_zero_velocity:
            # Un Move de modulo ~0 NUNCA se envia como Move(0,0,0): se enruta a
            # StopMove (Sport Mode puede ignorar el Move cero).
            api_name = GO2_STOP_API_NAME
        else:
            mapped = gait_to_api.get(normalized)
            api_name = str(mapped) if mapped else GO2_MOVE_API_NAME

        is_stop = api_name == GO2_STOP_API_NAME

        # Defensa en profundidad: un truco agresivo se rechaza siempre.
        if api_name in hard_blocked:
            raise RuntimeError(
                f"Accion '{action}' (api {api_name}) prohibida en el robot real "
                "por la allowlist de seguridad (acrobacias/danzas bloqueadas)."
            )

        # Allowlist por perfil (StopMove siempre permitido).
        allowed = {str(name) for name in profile.get("allow", [])}
        if not is_stop and api_name not in allowed:
            raise RuntimeError(
                f"Accion '{action}' (api {api_name}) no permitida en el perfil "
                f"'{profile_key}'. Permitidos: {sorted(allowed)}."
            )

        caps = profile.get("caps", {}) if isinstance(profile, dict) else {}
        requires_confirmation = api_name in {
            str(name) for name in profile.get("confirm", [])
        }

        routing: dict[str, object] = {
            "command_set": str(
                self.action_allowlist.get("command_set", {}).get("id", "unknown")
                if isinstance(self.action_allowlist.get("command_set"), dict)
                else "unknown"
            ),
            "api_name": api_name,
            "api_id": self._api_id_for(api_name),
            "verify_on_robot": bool(
                self.action_allowlist.get("command_set", {}).get(
                    "verify_on_robot", True
                )
                if isinstance(self.action_allowlist.get("command_set"), dict)
                else True
            ),
            "profile": profile_key,
            "is_stop": is_stop,
            "requires_confirmation": requires_confirmation,
        }

        if is_stop:
            physical_send = self._stopmove_dedupe_decision()
            routing["physical_send"] = physical_send
            routing["deduplicated"] = not physical_send
            routing["rationale"] = "Parada enrutada a StopMove (nunca Move(0,0,0))."
            return routing

        # Movimiento real: exige odometria fresca si el gate esta armado.
        self._check_motion_freshness(api_name)
        capped, caps_applied = _apply_velocity_caps(velocity, caps)
        routing["physical_send"] = True
        routing["deduplicated"] = False
        if capped is not None:
            routing["requested_velocity"] = {
                "vx": velocity[0],
                "vy": velocity[1],
                "vyaw": velocity[2],
            }
            routing["capped_velocity"] = {
                "vx": capped[0],
                "vy": capped[1],
                "vyaw": capped[2],
            }
            routing["caps_applied"] = caps_applied
        routing["caps"] = dict(caps) if isinstance(caps, dict) else {}
        routing["rationale"] = "Movimiento enrutado a Move con velocidades capadas."
        return routing

    def _active_allowlist_profile(self) -> str:
        if self.real_full_enabled:
            return "full_lab"
        if self.real_navigation_enabled:
            return "mapped_lab"
        if self.real_motion_enabled:
            return "micro_lab"
        return "safe_lab"

    def _allowlist_profile(self, profile_key: str) -> dict[str, object]:
        profiles = self.action_allowlist.get("profiles", {})
        if isinstance(profiles, dict) and isinstance(profiles.get(profile_key), dict):
            return profiles[profile_key]
        return {"allow": [GO2_STOP_API_NAME], "confirm": [], "caps": {}}

    def _api_id_for(self, api_name: str) -> int | None:
        command_set = self.action_allowlist.get("command_set", {})
        if not isinstance(command_set, dict):
            return None
        api_ids = command_set.get("api_ids", {})
        if not isinstance(api_ids, dict):
            return None
        value = api_ids.get(api_name)
        return int(value) if isinstance(value, (int, float)) else None

    def _check_motion_freshness(self, api_name: str) -> None:
        """Bloquea el movimiento si se exige odometria fresca y no la hay.

        OFF por defecto: solo se arma con TFG_GO2_REQUIRE_FRESH_ODOM=1 y un
        proveedor de odometria real inyectado (en laboratorio). StopMove nunca
        pasa por aqui.
        """
        if api_name == GO2_STOP_API_NAME:
            return
        if not self.require_fresh_odom:
            return
        provider = self._odom_freshness_provider
        age = provider() if provider is not None else None
        if age is None:
            raise RuntimeError(
                "Movimiento real bloqueado: sin odometria fresca (no hay datos de "
                "odometria). Solo se permite StopMove hasta recibir estado del robot."
            )
        if age > self.odom_max_age_s:
            raise RuntimeError(
                "Movimiento real bloqueado: odometria obsoleta "
                f"({age:.3f}s > {self.odom_max_age_s:.3f}s). Solo se permite StopMove."
            )

    def _stopmove_dedupe_decision(self) -> bool:
        """Decide si esta parada se envia fisicamente o se deduplica.

        Devuelve True si debe enviarse (primera parada o fuera de la ventana),
        False si se deduplica. Actualiza la marca temporal solo cuando se envia.
        """
        now = self._clock()
        last = self._last_stopmove_send_monotonic
        if last is None or (now - last) >= self.stopmove_dedupe_window_s:
            self._last_stopmove_send_monotonic = now
            return True
        return False

    def _append_audit_record(self, record: dict[str, object]) -> None:
        self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.audit_log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True))
            handle.write("\n")

    def _publish_ros2_string(self, record: dict[str, object]) -> None:
        self._require_supervised_publish_gate(record)
        self._require_live_motion_gate(record)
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
            timeout=_env_float("TFG_GO2_COMMAND_TIMEOUT_SECONDS", 5.0),
        )

    def _live_motion_gate_status(self) -> dict[str, object]:
        gate = self.motion_safety_gate
        if gate is None:
            return {
                "available": False,
                "reason": "MotionSafetyGate no inyectado; el movimiento fisico se bloquea.",
            }
        status = getattr(gate, "status", None)
        if not callable(status):
            return {
                "available": False,
                "reason": "MotionSafetyGate no expone status(); el movimiento se bloquea.",
            }
        try:
            payload = status()
        except Exception as exc:  # pragma: no cover - defensa ante adaptadores externos
            return {
                "available": False,
                "reason": f"MotionSafetyGate no consultable: {exc}.",
            }
        return {
            "available": True,
            "status": payload if isinstance(payload, dict) else {"value": payload},
        }

    def _require_live_motion_gate(self, record: dict[str, object]) -> None:
        """Autoriza el ultimo salto a hardware con estado vivo, no con un informe.

        StopMove y acciones sin locomocion no dependen de este gate. Cualquier Move
        publicado exige una instancia alimentada por telemetria ROS reciente. La
        ausencia del adaptador es un bloqueo deliberado, nunca un bypass.
        """
        if record.get("category") != "locomotion":
            return
        routing = record.get("vendor_routing")
        if isinstance(routing, dict) and routing.get("is_stop") is True:
            return

        gate = self.motion_safety_gate
        if gate is None:
            raise RuntimeError(
                "Movimiento fisico bloqueado: falta MotionSafetyGate vivo alimentado "
                "por LiDAR, estado del robot, enlace, modo y odometria."
            )

        action = str(record.get("action", "")).strip().lower()
        if action in GO2_NAVIGATION_ACTIONS:
            evaluator = getattr(gate, "allows_navigation", None)
            if not callable(evaluator):
                raise RuntimeError(
                    "Movimiento fisico bloqueado: el gate no valida navegacion."
                )
            decision = evaluator()
        else:
            evaluator = getattr(gate, "allows_move", None)
            if not callable(evaluator):
                raise RuntimeError(
                    "Movimiento fisico bloqueado: el gate no valida Move."
                )
            parameters = record.get("parameters")
            params = parameters if isinstance(parameters, dict) else {}
            routing_params = routing if isinstance(routing, dict) else {}
            capped = routing_params.get("capped_velocity")
            velocity = capped if isinstance(capped, dict) else params
            vx = _float_or_zero(velocity.get("vx"))
            dx = _float_or_zero(params.get("dx_m"))
            dy = _float_or_zero(params.get("dy_m"))
            pose = self._odom_pose_provider() if self._odom_pose_provider else None
            x = float(pose[0]) if pose is not None else None
            y = float(pose[1]) if pose is not None else None
            decision = evaluator(
                forward=vx > GO2_ZERO_VELOCITY_EPS or dx > GO2_ZERO_VELOCITY_EPS,
                x=x,
                y=y,
                dx=dx,
                dy=dy,
                kind=str(routing_params.get("api_name", GO2_MOVE_API_NAME)),
            )

        if not bool(getattr(decision, "allowed", False)):
            reasons = getattr(decision, "reasons", ())
            detail = ", ".join(str(item) for item in reasons) or "estado no autorizado"
            raise RuntimeError(
                "Movimiento fisico bloqueado por MotionSafetyGate vivo: " + detail
            )

    def _require_supervised_publish_gate(self, record: dict[str, object]) -> None:
        routing = record.get("vendor_routing")
        if (
            record.get("category") == "safety"
            and isinstance(routing, dict)
            and routing.get("is_stop") is True
        ):
            if self.command_topic != GO2_BRIDGE_TOPIC:
                raise RuntimeError(
                    "StopMove solo puede publicarse al bridge fijo "
                    f"{GO2_BRIDGE_TOPIC}."
                )
            return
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
        expected_profile = self._contract_target_profile()
        report_profile = str(report.get("canonical_target_profile") or "").strip()
        if report_profile != expected_profile:
            return {
                "allowed": False,
                "required": True,
                "reason": (
                    "El perfil del informe presencial no coincide con el runtime: "
                    f"{report_profile or 'ausente'} != {expected_profile}."
                ),
                "report_path": str(self.gate_report_path),
            }
        generated_at = _parse_datetime(report.get("generated_at"))
        now = datetime.now(timezone.utc)
        max_report_age_s = _env_float("TFG_GO2_GATE_REPORT_MAX_AGE_S", 900.0)
        report_age_s = (
            (now - generated_at).total_seconds() if generated_at is not None else None
        )
        if (
            report_age_s is None
            or report_age_s < -5.0
            or report_age_s > max_report_age_s
        ):
            return {
                "allowed": False,
                "required": True,
                "reason": (
                    "El informe presencial esta caducado o no tiene fecha valida; "
                    "genera evidencia nueva antes de publicar movimiento."
                ),
                "report_path": str(self.gate_report_path),
                "report_age_s": report_age_s,
                "max_report_age_s": max_report_age_s,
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
        required_gate_ids = self._contract_required_gate_ids(expected_profile)
        missing = sorted(
            gate_id for gate_id in required_gate_ids if gates.get(gate_id) != "PASS"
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
            "reason": (
                "Flag supervisado e informe presencial completo validados para "
                f"{expected_profile}."
            ),
            "report_path": str(self.gate_report_path),
            "canonical_target_profile": expected_profile,
            "required_gate_ids": required_gate_ids,
            "report_age_s": report_age_s,
        }

    def _contract_target_profile(self) -> str:
        direct = TARGET_MODE_TO_CONTRACT_PROFILE.get(self.target_mode)
        if direct and self.target_mode != "HARDWARE":
            return direct
        if self.real_full_enabled:
            return "HARDWARE_FULL_LAB"
        if self.real_navigation_enabled:
            return "HARDWARE_MAPPED_LAB"
        if self.real_arm_enabled:
            return "HARDWARE_ARM_LAB"
        if self.real_motion_enabled:
            return "HARDWARE_MICRO_LAB"
        profile_key = self._active_allowlist_profile()
        return {
            "safe_lab": "HARDWARE_SAFE_LAB",
            "micro_lab": "HARDWARE_MICRO_LAB",
            "mapped_lab": "HARDWARE_MAPPED_LAB",
            "full_lab": "HARDWARE_FULL_LAB",
        }.get(profile_key, "HARDWARE_SAFE_LAB")

    def _contract_required_gate_ids(self, profile_name: str) -> list[str]:
        profiles = self.adapter_contract.get("profiles")
        profile = profiles.get(profile_name) if isinstance(profiles, dict) else None
        values = (
            profile.get("required_runtime_gates") if isinstance(profile, dict) else None
        )
        if not isinstance(values, list) or not values:
            raise RuntimeError(
                f"Contrato Go2 sin required_runtime_gates para {profile_name}."
            )
        gate_ids = [str(value).strip() for value in values]
        if any(not value for value in gate_ids) or len(gate_ids) != len(set(gate_ids)):
            raise RuntimeError(
                f"Contrato Go2 invalido: gates vacios o duplicados para {profile_name}."
            )
        return gate_ids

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


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _float_or_zero(value: object) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return 0.0


def _parse_datetime(value: object) -> datetime | None:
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


def _load_json_object(path: Path) -> dict[str, object]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


# Claves de parametros aceptadas como componentes de un vector de velocidad. Se
# admiten alias en castellano/ingles; el desplazamiento (distance_m/turn_deg) no
# es velocidad y no entra aqui (el bridge lo convierte con su propio limitador).
_VELOCITY_KEYS = {
    "vx": ("vx", "linear_x", "linear_m_s", "velocidad_lineal", "vel_x"),
    "vy": ("vy", "linear_y", "lateral_m_s", "vel_y"),
    "vyaw": ("vyaw", "angular_z", "angular_rad_s", "velocidad_angular", "yaw_rate"),
}


def _extract_velocity(
    parameters: dict[str, object],
) -> tuple[float, float, float] | None:
    """Extrae (vx, vy, vyaw) de los parametros si hay alguna clave de velocidad.

    Devuelve None si el comando no trae ninguna componente de velocidad (p. ej.
    una navegacion por nombre de punto), en cuyo caso NO se aplica la regla de
    'modulo cero -> StopMove' (no hay velocidad que evaluar).
    """
    if not isinstance(parameters, dict):
        return None
    found = False
    values = [0.0, 0.0, 0.0]
    for index, (_axis, aliases) in enumerate(_VELOCITY_KEYS.items()):
        for alias in aliases:
            if alias in parameters:
                raw = parameters[alias]
                if isinstance(raw, (int, float)):
                    values[index] = float(raw)
                    found = True
                    break
    if not found:
        return None
    return (values[0], values[1], values[2])


def _apply_velocity_caps(
    velocity: tuple[float, float, float] | None,
    caps: object,
) -> tuple[tuple[float, float, float] | None, bool]:
    """Capa cada componente de velocidad a su maximo de perfil (preservando signo).

    Devuelve (velocidad_capada, se_aplico_algun_cap). Si no hay velocidad o caps,
    devuelve (velocidad, False).
    """
    if velocity is None or not isinstance(caps, dict):
        return velocity, False
    limits = (
        float(caps.get("linear_m_s_max", float("inf"))),
        float(caps.get("lateral_m_s_max", float("inf"))),
        float(caps.get("angular_rad_s_max", float("inf"))),
    )
    capped = list(velocity)
    applied = False
    for index, limit in enumerate(limits):
        if limit < 0:
            limit = 0.0
        magnitude = abs(capped[index])
        if magnitude > limit:
            sign = 1.0 if capped[index] >= 0 else -1.0
            capped[index] = sign * limit
            applied = True
    return (capped[0], capped[1], capped[2]), applied


def _load_action_allowlist(path: Path) -> dict[str, object]:
    """Carga la allowlist YAML; si falta o es invalida, usa el respaldo embebido.

    Resiliente por diseno: el blindaje de seguridad nunca debe caer porque falte
    un fichero de config. El YAML, cuando existe y es valido, tiene prioridad.
    """
    try:
        import yaml  # import perezoso: pyyaml es dep estandar de ROS2/tests.

        if path.is_file():
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("profiles"):
                return data
    except Exception:  # noqa: BLE001 - fallback intencional a la allowlist segura.
        pass
    return _DEFAULT_ACTION_ALLOWLIST


def _find_repo_root() -> Path:
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "config" / "hri" / "proactive_assistant_graph.json").exists():
            return parent
    return Path(os.getenv("TFG_REPO_ROOT", Path.cwd())).resolve()
