from __future__ import annotations

import json
import os
from typing import Optional

from pydantic import BaseModel

from intent_parser import CommandAction, CommandTarget, HighLevelCommand

DEFAULT_GEOFENCE_POLYGON: tuple[tuple[float, float], ...] = (
    (-3.4, -3.0),
    (3.4, -3.0),
    (3.4, 3.5),
    (-3.4, 3.5),
)

# Geofence amplio para simulacion permisiva: en sim queremos libertad (seguro pero
# no bloqueante). Solo se usa cuando TFG_SIM_PERMISSIVE=1 y NO es hardware.
PERMISSIVE_GEOFENCE_POLYGON: tuple[tuple[float, float], ...] = (
    (-50.0, -50.0),
    (50.0, -50.0),
    (50.0, 50.0),
    (-50.0, 50.0),
)

HARDWARE_PROFILE_MODES = {
    "HARDWARE",
    "HARDWARE_SAFE_LAB",
    "HARDWARE_MICRO_LAB",
    "HARDWARE_MAPPED_LAB",
    "HARDWARE_ARM_LAB",
    "HARDWARE_FULL_LAB",
}

# These actions require the physical D1 arm. Keep this policy-local rather than
# inferring hardware availability from language, perception, or a runtime profile.
D1_ARM_DEPENDENT_ACTIONS = frozenset(
    {
        CommandAction.ARM_READY,
        CommandAction.ARM_STOW,
        CommandAction.GRIPPER_OPEN,
        CommandAction.GRIPPER_CLOSE,
        CommandAction.PICK_MARKER_OBJECT,
        CommandAction.PUSH_OBJECT,
        CommandAction.GRASP_OBJECT,
        CommandAction.PRESS_BUTTON,
    }
)

D1_HARDWARE_EVIDENCE_SCHEMA = "tfg.d1.hardware-arm-installation.v1"

# The D1 arm is a simulation-only capability in this project.  Keep the
# historical evidence parser for offline compatibility, but never let a profile,
# environment flag, or fabricated evidence manifest authorize a Go2 arm command.
D1_REAL_HARD_DISABLED = True


def d1_hardware_installation_verified(
    requested: bool | None = None,
) -> bool:
    """Return whether a physical D1 arm may be treated as installed.

    The current project scope keeps D1 simulation-only.  Historical evidence is
    still parsed below for backwards-compatible offline tooling, but the hard
    policy must win before any profile, flag or manifest can authorize hardware.
    """

    if D1_REAL_HARD_DISABLED:
        return False

    if requested is None:
        requested = _env_flag("TFG_D1_HARDWARE_ARM_CAPABILITY_ENABLE")
    if not requested:
        return False
    raw_path = os.getenv("TFG_D1_HARDWARE_ARM_INSTALLATION_EVIDENCE", "").strip()
    if not raw_path:
        return False
    try:
        with open(os.path.expanduser(raw_path), encoding="utf-8") as stream:
            evidence = json.load(stream)
    except (OSError, TypeError, json.JSONDecodeError):
        return False
    if (
        not isinstance(evidence, dict)
        or evidence.get("schema") != D1_HARDWARE_EVIDENCE_SCHEMA
    ):
        return False
    return all(
        evidence.get(field) is True
        for field in (
            "installed",
            "calibrated",
            "moveit_validated",
            "physical_stop_verified",
        )
    )


class SafetyDecision(BaseModel):
    allowed: bool
    requires_confirmation: bool = False
    required_confirmations: int = 0
    safety_level: str = "ok"
    reason: Optional[str] = None

    def __init__(self, **data: object) -> None:
        super().__init__(**data)
        if self.requires_confirmation and self.required_confirmations < 1:
            object.__setattr__(self, "required_confirmations", 1)


class SafetySupervisor:
    def __init__(
        self,
        *,
        max_distance_m: float = 3.0,
        max_turn_deg: float = 180.0,
        max_nav_goal_distance_m: float = 8.0,
        geofence_polygon: tuple[tuple[float, float], ...] = DEFAULT_GEOFENCE_POLYGON,
        emergency_stop_engaged: bool = False,
        target_mode: str | None = None,
        real_motion_enabled: bool | None = None,
        real_navigation_enabled: bool | None = None,
        real_arm_enabled: bool | None = None,
        real_full_enabled: bool | None = None,
        hardware_arm_capability_enabled: bool | None = None,
        real_micro_forward_m: float | None = None,
        real_micro_backward_m: float | None = None,
        real_micro_turn_deg: float | None = None,
    ) -> None:
        self.max_distance_m = max_distance_m
        self.max_turn_deg = max_turn_deg
        self.max_nav_goal_distance_m = max_nav_goal_distance_m
        self.geofence_polygon = geofence_polygon
        self.emergency_stop_engaged = emergency_stop_engaged
        raw_target_mode = (
            (target_mode or os.getenv("TFG_TARGET_MODE", "SIMULATION")).strip().upper()
        )
        self.requested_target_mode = raw_target_mode
        self.target_mode = (
            "HARDWARE" if raw_target_mode in HARDWARE_PROFILE_MODES else raw_target_mode
        )
        explicit_safe_profile = raw_target_mode == "HARDWARE_SAFE_LAB"
        if real_motion_enabled is None:
            real_motion_enabled = _env_flag("TFG_GO2_REAL_MOTION_ENABLE")
        if real_navigation_enabled is None:
            real_navigation_enabled = _env_flag("TFG_GO2_REAL_NAV_ENABLE")
        if real_arm_enabled is None:
            real_arm_enabled = _env_flag(
                "TFG_GO2_REAL_ARM_ENABLE"
            ) or raw_target_mode in {"HARDWARE_ARM_LAB", "HARDWARE_FULL_LAB"}
        if real_full_enabled is None:
            real_full_enabled = (
                _env_flag("TFG_GO2_REAL_FULL_ENABLE")
                or raw_target_mode == "HARDWARE_FULL_LAB"
            )
        if hardware_arm_capability_enabled is None:
            hardware_arm_capability_enabled = _env_flag(
                "TFG_D1_HARDWARE_ARM_CAPABILITY_ENABLE"
            )
        if real_micro_forward_m is None:
            real_micro_forward_m = _env_float("TFG_GO2_REAL_MICRO_FORWARD_M", 0.20)
        if real_micro_backward_m is None:
            real_micro_backward_m = _env_float("TFG_GO2_REAL_MICRO_BACKWARD_M", 0.10)
        if real_micro_turn_deg is None:
            real_micro_turn_deg = _env_float("TFG_GO2_REAL_MICRO_TURN_DEG", 15.0)
        self.real_motion_enabled = not explicit_safe_profile and bool(
            real_motion_enabled
        )
        self.real_navigation_enabled = not explicit_safe_profile and bool(
            real_navigation_enabled
        )
        self.real_arm_enabled = (
            False
            if D1_REAL_HARD_DISABLED
            else (not explicit_safe_profile and bool(real_arm_enabled))
        )
        self.real_full_enabled = not explicit_safe_profile and bool(real_full_enabled)
        # A real-motion/profile interlock is not evidence that the D1 arm exists.
        # This capability remains closed unless the installed arm is explicitly declared.
        self.hardware_arm_capability_enabled = False
        self.real_micro_forward_m = float(real_micro_forward_m)
        self.real_micro_backward_m = float(real_micro_backward_m)
        self.real_micro_turn_deg = float(real_micro_turn_deg)

        # Simulacion permisiva: seguro pero NO bloqueante. Solo aplica fuera de
        # hardware y con TFG_SIM_PERMISSIVE=1. Ensancha limites/geofence y elimina
        # las confirmaciones de lo que ya esta permitido (ver _relax_for_simulation).
        # HARDWARE_* NUNCA entra aqui: sus puertas siguen intactas.
        self.simulation_permissive = (
            _env_flag("TFG_SIM_PERMISSIVE") and self.target_mode != "HARDWARE"
        )
        if self.simulation_permissive:
            self.max_distance_m = max(self.max_distance_m, 50.0)
            self.max_turn_deg = max(self.max_turn_deg, 3600.0)
            self.max_nav_goal_distance_m = max(self.max_nav_goal_distance_m, 50.0)
            self.geofence_polygon = PERMISSIVE_GEOFENCE_POLYGON

    def evaluate(self, command: HighLevelCommand) -> SafetyDecision:
        decision = self._evaluate_core(command)
        if self.simulation_permissive:
            decision = self._relax_for_simulation(decision)
        return decision

    def _relax_for_simulation(self, decision: SafetyDecision) -> SafetyDecision:
        # En sim permisivo, lo permitido NO exige confirmacion humana (fluidez).
        # Lo bloqueado sigue bloqueado (UNKNOWN, parametros invalidos, parada de
        # emergencia). HARDWARE_* nunca llega aqui.
        if decision.allowed and decision.requires_confirmation:
            return SafetyDecision(
                allowed=True,
                requires_confirmation=False,
                safety_level="ok",
                reason=(decision.reason or "") + " [sim permisivo: sin confirmacion]",
            )
        return decision

    def _evaluate_core(self, command: HighLevelCommand) -> SafetyDecision:
        if command.action == CommandAction.UNKNOWN:
            return SafetyDecision(
                allowed=False,
                requires_confirmation=False,
                safety_level="blocked",
                reason="No se identifico una accion valida.",
            )

        person_policy_violation = self._validate_person_policy(command)
        if person_policy_violation is not None:
            return person_policy_violation

        if self.target_mode == "HARDWARE":
            arm_capability_decision = self._evaluate_hardware_d1_capability(command)
            if arm_capability_decision is not None:
                return arm_capability_decision

        object_contract_violation = self._validate_object_action_contract(command)
        if object_contract_violation is not None:
            return object_contract_violation

        if self.target_mode == "HARDWARE":
            hardware_decision = self._evaluate_hardware_safe_lab(command)
            if hardware_decision is not None:
                return hardware_decision

        if command.action in {
            CommandAction.STOP,
            CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE,
            CommandAction.REPORT_STATUS,
            CommandAction.STATUS,
        }:
            return SafetyDecision(allowed=True)

        if self.emergency_stop_engaged:
            return SafetyDecision(
                allowed=False,
                requires_confirmation=False,
                safety_level="blocked",
                reason="El sistema esta en parada de emergencia.",
            )

        if command.target == CommandTarget.BASE:
            return self._evaluate_base_motion(command)

        if command.target == CommandTarget.VISION:
            return SafetyDecision(allowed=True)

        if command.target == CommandTarget.ARM:
            required_confirmations = 2 if self.target_mode == "HARDWARE" else 1
            return SafetyDecision(
                allowed=True,
                requires_confirmation=True,
                required_confirmations=required_confirmations,
                safety_level="confirm",
                reason=(
                    "Las acciones del brazo real requieren doble confirmacion humana."
                    if required_confirmations == 2
                    else "Las acciones del brazo requieren confirmacion humana."
                ),
            )

        if command.action in {
            CommandAction.INSPECT,
            CommandAction.INSPECT_MARKER,
            CommandAction.INSPECT_HAZARD_ZONE,
            CommandAction.PICK_MARKER_OBJECT,
            CommandAction.FIND_VISUAL_TARGET,
            CommandAction.GUIDED_DEMO_ROUTE,
            CommandAction.CONTINUE_GUIDED_ROUTE,
        }:
            if "x_m" in command.parameters and "y_m" in command.parameters:
                geofence_decision = self._evaluate_geofenced_goal(command)
                if not geofence_decision.allowed:
                    return geofence_decision
            return SafetyDecision(
                allowed=True,
                requires_confirmation=True,
                safety_level="confirm",
                reason="La tarea de percepcion/manipulacion debe confirmarse antes de ejecutar hardware real.",
            )

        if command.action == CommandAction.PUSH_OBJECT:
            return SafetyDecision(
                allowed=True,
                requires_confirmation=True,
                safety_level="confirm",
                reason="Empuje suave simulado con distancia acotada y zona despejada.",
            )

        return SafetyDecision(allowed=True)

    @staticmethod
    def _validate_person_policy(
        command: HighLevelCommand,
    ) -> SafetyDecision | None:
        """Politica de persona: aproximacion a distancia de seguridad SI; contacto NO.

        El robot puede observar y aproximarse a una persona (deteniendose a la
        distancia social que impone el standoff del approach_goal), pero NUNCA
        empujarla, agarrarla ni pulsar sobre ella. Backstop independiente del
        parser: aunque algun camino genere una accion de CONTACTO dirigida a una
        persona, el supervisor la bloquea fail-closed (allowed=False, no relajable
        por simulacion permisiva), en SIMULATION y HARDWARE.
        """
        object_class = str(command.parameters.get("object_class", "")).strip().lower()
        target_name = str(command.parameters.get("target_name", "")).strip().lower()
        if object_class != "person" and "person" not in target_name:
            return None
        if command.action in {
            CommandAction.PUSH_OBJECT,
            CommandAction.GRASP_OBJECT,
            CommandAction.PRESS_BUTTON,
        }:
            return SafetyDecision(
                allowed=False,
                requires_confirmation=False,
                safety_level="blocked",
                reason=(
                    "No se permite empujar, agarrar ni pulsar sobre una persona; "
                    "solo observarla o aproximarse a distancia de seguridad."
                ),
            )
        return None

    def _validate_object_action_contract(
        self,
        command: HighLevelCommand,
    ) -> SafetyDecision | None:
        """Rechaza combinaciones objeto-accion invalidas antes de elegir runtime."""
        if command.action not in {
            CommandAction.PUSH_OBJECT,
            CommandAction.GRASP_OBJECT,
            CommandAction.PRESS_BUTTON,
        }:
            return None

        object_class = str(command.parameters.get("object_class", "unknown"))
        target_name = str(command.parameters.get("target_name", "unknown"))

        if command.action == CommandAction.PUSH_OBJECT:
            try:
                distance_m = float(command.parameters.get("distance_m", 0.0))
            except (TypeError, ValueError):
                distance_m = 0.0
            if object_class not in {"ball", "soft_object"}:
                return SafetyDecision(
                    allowed=False,
                    safety_level="blocked",
                    reason=(
                        "El empuje solo esta permitido para pelota u objeto blando "
                        "validado."
                    ),
                )
            if not 0.0 < distance_m <= 0.25:
                return SafetyDecision(
                    allowed=False,
                    safety_level="blocked",
                    reason="El empuje debe estar acotado a un maximo de 0.25 m.",
                )

        if command.action == CommandAction.GRASP_OBJECT and object_class not in {
            "bottle",
            "soft_object",
        }:
            return SafetyDecision(
                allowed=False,
                safety_level="blocked",
                reason=(
                    "El agarre solo esta definido para la botella de demostracion "
                    "o un objeto blando validado."
                ),
            )

        simulation_validated_red_button = bool(
            self.target_mode != "HARDWARE"
            and object_class == "button"
            and str(command.parameters.get("color", "")).strip().lower() == "red"
            and str(command.parameters.get("object_id", "")).strip()
            and command.parameters.get("perception_validated") is True
        )
        if command.action == CommandAction.PRESS_BUTTON and not (
            object_class == "button"
            and (target_name == "button_red" or simulation_validated_red_button)
        ):
            return SafetyDecision(
                allowed=False,
                safety_level="blocked",
                reason=(
                    "Solo se permite pulsar el boton rojo de demostracion "
                    "identificado por el sistema."
                ),
            )

        return None

    def _evaluate_hardware_safe_lab(
        self, command: HighLevelCommand
    ) -> SafetyDecision | None:
        if command.action in {
            CommandAction.STOP,
            CommandAction.REPORT_STATUS,
            CommandAction.STATUS,
        }:
            return SafetyDecision(allowed=True)

        if command.action == CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE:
            return SafetyDecision(
                allowed=True,
                requires_confirmation=False,
                safety_level="ok",
                reason=(
                    "Modo hardware: se interpreta primero como parada/abort, "
                    "sin navegar a zona segura salvo que exista mapa real validado."
                ),
            )

        if command.action == CommandAction.TAKE_SNAPSHOT:
            return SafetyDecision(
                allowed=True,
                requires_confirmation=False,
                safety_level="ok",
                reason="Lectura de camara permitida en modo hardware seguro.",
            )

        if command.action in {CommandAction.MOVE_FORWARD, CommandAction.MOVE_BACKWARD}:
            distance = float(command.parameters.get("distance_m", 0.0))
            micro_limit = (
                self.real_micro_forward_m
                if command.action == CommandAction.MOVE_FORWARD
                else self.real_micro_backward_m
            )
            if 0 < distance <= micro_limit:
                if self.real_motion_enabled or self.real_full_enabled:
                    return SafetyDecision(
                        allowed=True,
                        requires_confirmation=True,
                        safety_level="confirm",
                        reason=(
                            "Micro-movimiento real habilitado por perfil hardware "
                            f"(distancia <= {micro_limit:.2f} m). Requiere confirmacion "
                            "humana, zona despejada y parada fisica disponible."
                        ),
                    )
                return SafetyDecision(
                    allowed=False,
                    requires_confirmation=False,
                    safety_level="blocked",
                    reason=(
                        "Micro-movimiento reconocido para la fase de laboratorio "
                        f"(<= {micro_limit:.2f} m), pero bloqueado hasta activar "
                        "TFG_GO2_REAL_MOTION_ENABLE=1 con parada real, adaptador "
                        "Unitree y zona fisica despejada."
                    ),
                )
            if self.real_full_enabled:
                return self._require_hardware_motion_confirmation(
                    self._evaluate_base_motion(command)
                )

        if command.action in {CommandAction.TURN_LEFT, CommandAction.TURN_RIGHT}:
            degrees = float(command.parameters.get("degrees", 0.0))
            if 0 < degrees <= self.real_micro_turn_deg:
                if self.real_motion_enabled or self.real_full_enabled:
                    return SafetyDecision(
                        allowed=True,
                        requires_confirmation=True,
                        safety_level="confirm",
                        reason=(
                            "Giro real pequeno habilitado por perfil hardware "
                            f"(<= {self.real_micro_turn_deg:.0f} grados). Requiere "
                            "confirmacion humana, zona despejada y parada fisica disponible."
                        ),
                    )
                return SafetyDecision(
                    allowed=False,
                    requires_confirmation=False,
                    safety_level="blocked",
                    reason=(
                        "Giro pequeno reconocido para la fase de laboratorio "
                        f"(<= {self.real_micro_turn_deg:.0f} grados), pero bloqueado "
                        "hasta activar TFG_GO2_REAL_MOTION_ENABLE=1 y validar parada real."
                    ),
                )
            if self.real_full_enabled:
                return self._require_hardware_motion_confirmation(
                    self._evaluate_base_motion(command)
                )

        if command.action == CommandAction.EXPLORE_ENVIRONMENT:
            scan_mode = str(command.parameters.get("mode") or "").strip().lower()
            if scan_mode in {
                "orbital_refresh",
                "external_orbital",
                "static_observation",
            }:
                return SafetyDecision(
                    allowed=True,
                    requires_confirmation=False,
                    safety_level="ok",
                    reason=(
                        "La camara orbital actualiza la observacion sin mover la base."
                    ),
                )
            if scan_mode not in {"lidar_coverage", "in_place_360"} or (
                "total_yaw_rad" not in command.parameters
            ):
                return SafetyDecision(
                    allowed=False,
                    requires_confirmation=False,
                    safety_level="blocked",
                    reason=(
                        "La observacion orbital no necesita giro. Un barrido LiDAR "
                        "solo se permite con una solicitud explicita y un angulo "
                        "total validado."
                    ),
                )
            if self.real_motion_enabled or self.real_full_enabled:
                return SafetyDecision(
                    allowed=True,
                    requires_confirmation=True,
                    safety_level="confirm",
                    reason=(
                        "Escaneo real habilitado por el interlock de movimiento. "
                        "Requiere zona despejada, parada fisica y confirmacion humana."
                    ),
                )
            return SafetyDecision(
                allowed=False,
                requires_confirmation=False,
                safety_level="blocked",
                reason=(
                    "Escaneo real reconocido pero bloqueado hasta activar "
                    "TFG_GO2_REAL_MOTION_ENABLE=1 con zona fisica despejada."
                ),
            )

        if command.action in {
            CommandAction.GO_TO_POSE,
            CommandAction.RETURN_HOME,
            CommandAction.GO_TO_CHARGING_STATION,
            CommandAction.PATROL_ROUTE,
            CommandAction.PATROL_HAZARDOUS_ZONES,
            CommandAction.APPROACH_MARKER,
            CommandAction.GUIDED_DEMO_ROUTE,
            CommandAction.CONTINUE_GUIDED_ROUTE,
        }:
            if self.real_navigation_enabled or self.real_full_enabled:
                return SafetyDecision(
                    allowed=True,
                    requires_confirmation=True,
                    safety_level="confirm",
                    reason=(
                        "Navegacion real habilitada por perfil hardware. Requiere mapa "
                        "real, TF estable, geofence fisico y confirmacion humana."
                    ),
                )
            return SafetyDecision(
                allowed=False,
                requires_confirmation=False,
                safety_level="blocked",
                reason=(
                    "Navegacion real reconocida pero bloqueada hasta activar "
                    "TFG_GO2_REAL_NAV_ENABLE=1 con mapa, TF, costmaps y geofence reales."
                ),
            )

        if self._requires_d1_arm_capability(command):
            return SafetyDecision(
                allowed=False,
                requires_confirmation=False,
                safety_level="blocked",
                reason=(
                    "El brazo D1 se mantiene exclusivamente en simulacion y no se "
                    "conecta al Go2 real."
                ),
            )

        return SafetyDecision(
            allowed=False,
            requires_confirmation=False,
            safety_level="blocked",
            reason=(
                "Modo hardware seguro sin mapa: movimiento, brazo y tareas "
                "autonomas quedan bloqueadas. Usa primero observabilidad, camara, "
                "rosbag y validacion manual del adaptador real."
            ),
        )

    def _evaluate_hardware_d1_capability(
        self, command: HighLevelCommand
    ) -> SafetyDecision | None:
        if (
            self._requires_d1_arm_capability(command)
            and not self.hardware_arm_capability_enabled
        ):
            return SafetyDecision(
                allowed=False,
                requires_confirmation=False,
                safety_level="blocked",
                reason=(
                    "El brazo D1 se mantiene exclusivamente en simulacion; no puedo "
                    "hacer acciones de contacto en el Go2 real. Puedo navegar, "
                    "observar con la camara o informar del estado."
                ),
            )
        return None

    @staticmethod
    def _requires_d1_arm_capability(command: HighLevelCommand) -> bool:
        if command.action in {
            CommandAction.STOP,
            CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE,
            CommandAction.REPORT_STATUS,
            CommandAction.STATUS,
        }:
            return False
        return (
            command.target == CommandTarget.ARM
            or command.action in D1_ARM_DEPENDENT_ACTIONS
        )

    def _evaluate_base_motion(self, command: HighLevelCommand) -> SafetyDecision:
        if command.action in {CommandAction.MOVE_FORWARD, CommandAction.MOVE_BACKWARD}:
            distance = float(command.parameters.get("distance_m", 0.0))
            if distance <= 0:
                return SafetyDecision(
                    allowed=False,
                    requires_confirmation=False,
                    safety_level="blocked",
                    reason="La distancia no es valida.",
                )
            if distance > self.max_distance_m:
                return SafetyDecision(
                    allowed=False,
                    requires_confirmation=False,
                    safety_level="blocked",
                    reason=f"La distancia supera el maximo permitido ({self.max_distance_m} m).",
                )
            if distance > 1.5:
                return SafetyDecision(
                    allowed=True,
                    requires_confirmation=True,
                    safety_level="confirm",
                    reason="Los desplazamientos largos deben confirmarse.",
                )
            return SafetyDecision(allowed=True)

        if command.action in {CommandAction.TURN_LEFT, CommandAction.TURN_RIGHT}:
            degrees = float(command.parameters.get("degrees", 0.0))
            if degrees <= 0:
                return SafetyDecision(
                    allowed=False,
                    requires_confirmation=False,
                    safety_level="blocked",
                    reason="El giro no es valido.",
                )
            if degrees > self.max_turn_deg:
                return SafetyDecision(
                    allowed=False,
                    requires_confirmation=False,
                    safety_level="blocked",
                    reason=f"El giro supera el maximo permitido ({self.max_turn_deg} grados).",
                )
            if degrees > 90:
                return SafetyDecision(
                    allowed=True,
                    requires_confirmation=True,
                    safety_level="confirm",
                    reason="Los giros grandes deben confirmarse.",
                )
            return SafetyDecision(allowed=True)

        if command.action in {
            CommandAction.GO_TO_POSE,
            CommandAction.GO_TO_CHARGING_STATION,
        }:
            return self._evaluate_geofenced_goal(command)

        if command.action == CommandAction.RETURN_HOME:
            return SafetyDecision(
                allowed=True,
                requires_confirmation=True,
                safety_level="confirm",
                reason="Volver al origen implica navegacion autonoma.",
            )

        if command.action == CommandAction.APPROACH_MARKER:
            return SafetyDecision(
                allowed=True,
                requires_confirmation=True,
                safety_level="confirm",
                reason="La aproximacion a marcador requiere confirmacion humana.",
            )

        if command.action in {
            CommandAction.PATROL_ROUTE,
            CommandAction.PATROL_HAZARDOUS_ZONES,
            CommandAction.EXPLORE_ENVIRONMENT,
            CommandAction.GUIDED_DEMO_ROUTE,
            CommandAction.CONTINUE_GUIDED_ROUTE,
        }:
            return SafetyDecision(
                allowed=True,
                requires_confirmation=True,
                safety_level="confirm",
                reason="La patrulla autonoma requiere confirmacion humana.",
            )

        return SafetyDecision(allowed=True)

    def _evaluate_geofenced_goal(self, command: HighLevelCommand) -> SafetyDecision:
        x_m = float(command.parameters.get("x_m", 0.0))
        y_m = float(command.parameters.get("y_m", 0.0))
        goal_distance = (x_m**2 + y_m**2) ** 0.5
        if goal_distance > self.max_nav_goal_distance_m:
            return SafetyDecision(
                allowed=False,
                requires_confirmation=False,
                safety_level="blocked",
                reason=(
                    "El objetivo de navegacion supera el radio maximo "
                    f"permitido ({self.max_nav_goal_distance_m} m)."
                ),
            )
        if not self._point_inside_geofence(x_m, y_m):
            return SafetyDecision(
                allowed=False,
                requires_confirmation=False,
                safety_level="blocked",
                reason="El objetivo queda fuera del geofence software de la simulacion.",
            )
        return SafetyDecision(
            allowed=True,
            requires_confirmation=True,
            safety_level="confirm",
            reason="La navegacion autonoma requiere confirmacion humana.",
        )

    def _require_hardware_motion_confirmation(
        self, decision: SafetyDecision
    ) -> SafetyDecision:
        if not decision.allowed:
            return decision
        return SafetyDecision(
            allowed=True,
            requires_confirmation=True,
            safety_level="confirm",
            reason=(
                "Movimiento real en HARDWARE_FULL_LAB habilitado, pero requiere "
                "confirmacion humana, zona despejada y parada fisica disponible."
            ),
        )

    def _point_inside_geofence(self, x_m: float, y_m: float) -> bool:
        inside = False
        points = self.geofence_polygon
        j = len(points) - 1
        for i, (xi, yi) in enumerate(points):
            xj, yj = points[j]
            if ((yi > y_m) != (yj > y_m)) and (
                x_m < (xj - xi) * (y_m - yi) / ((yj - yi) or 1e-9) + xi
            ):
                inside = not inside
            j = i
        return inside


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
