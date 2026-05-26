from __future__ import annotations

from pydantic import BaseModel

from intent_parser import CommandAction, CommandTarget, HighLevelCommand


DEFAULT_GEOFENCE_POLYGON: tuple[tuple[float, float], ...] = (
    (-2.7, -2.25),
    (2.75, -2.25),
    (2.75, 2.85),
    (-2.7, 2.85),
)


class SafetyDecision(BaseModel):
    allowed: bool
    requires_confirmation: bool = False
    safety_level: str = "ok"
    reason: str | None = None


class SafetySupervisor:
    def __init__(
        self,
        *,
        max_distance_m: float = 3.0,
        max_turn_deg: float = 180.0,
        max_nav_goal_distance_m: float = 8.0,
        geofence_polygon: tuple[tuple[float, float], ...] = DEFAULT_GEOFENCE_POLYGON,
        emergency_stop_engaged: bool = False,
    ) -> None:
        self.max_distance_m = max_distance_m
        self.max_turn_deg = max_turn_deg
        self.max_nav_goal_distance_m = max_nav_goal_distance_m
        self.geofence_polygon = geofence_polygon
        self.emergency_stop_engaged = emergency_stop_engaged

    def evaluate(self, command: HighLevelCommand) -> SafetyDecision:
        if command.action == CommandAction.UNKNOWN:
            return SafetyDecision(
                allowed=False,
                requires_confirmation=False,
                safety_level="blocked",
                reason="No se identifico una accion valida.",
            )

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
            return SafetyDecision(
                allowed=True,
                requires_confirmation=True,
                safety_level="confirm",
                reason="Las acciones del brazo requieren confirmacion humana.",
            )

        if command.action in {
            CommandAction.INSPECT,
            CommandAction.INSPECT_MARKER,
            CommandAction.INSPECT_HAZARD_ZONE,
            CommandAction.PICK_MARKER_OBJECT,
            CommandAction.FIND_VISUAL_TARGET,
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

        return SafetyDecision(allowed=True)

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
