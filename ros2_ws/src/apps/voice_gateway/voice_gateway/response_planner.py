from __future__ import annotations

from typing import Any

from intent_parser import CommandAction, HighLevelCommand


class DialogueResponsePlanner:
    """Closed response planner for HRI text shown/spoken to the operator.

    This module formats user-facing dialogue only. It does not parse, authorize,
    dispatch or observe ROS state.
    """

    def for_command(self, command: HighLevelCommand) -> str:
        if command.action in {CommandAction.REPORT_STATUS, CommandAction.STATUS}:
            return "Voy a comprobar mi estado."
        if command.action == CommandAction.TAKE_SNAPSHOT:
            return "De acuerdo. Preparare una foto."
        if command.action == CommandAction.STOP:
            return "De acuerdo. Pedire que pare."
        if command.action == CommandAction.GUIDED_DEMO_ROUTE:
            return "De acuerdo. Preparare el recorrido."
        if command.action == CommandAction.CONTINUE_GUIDED_ROUTE:
            return "De acuerdo. Preparare el siguiente tramo."
        if command.action == CommandAction.PUSH_OBJECT:
            return "De acuerdo. Preparare un empujon suave."
        if command.action == CommandAction.GRASP_OBJECT:
            return "De acuerdo. Preparare el agarre."
        if command.action == CommandAction.PRESS_BUTTON:
            return "De acuerdo. Preparare una pulsacion."
        if command.target.value == "base":
            return "De acuerdo. Preparare el movimiento."
        if command.target.value == "arm":
            return "De acuerdo. Preparare el brazo."
        return "De acuerdo. Preparare la tarea."

    def for_confirmation(
        self, action: str | None, target_descriptor: str | None
    ) -> str:
        target = target_descriptor or "el objetivo indicado"
        responses = {
            "push": f"De acuerdo. Preparare un empujon suave sobre {target}.",
            "hold": f"De acuerdo. Preparare el agarre de {target}.",
            "press": f"De acuerdo. Preparare una pulsacion sobre {target}.",
            "go": f"De acuerdo. Preparare el movimiento hacia {target}.",
            "approach": f"De acuerdo. Preparare la aproximacion a {target}.",
            "inspect": f"De acuerdo. Preparare la inspeccion de {target}.",
        }
        response = responses.get(
            action,
            "De acuerdo. He entendido la accion.",
        )
        return response

    def for_blocked(self, safety_payload: dict[str, Any] | None) -> str:
        reason = safety_payload.get("reason") if safety_payload else None
        return "Ahora no puedo hacer eso. " f"{self._public_block_reason(reason)}"

    @staticmethod
    def _public_block_reason(reason: object) -> str:
        raw = str(reason or "").strip()
        normalized = raw.lower().replace("_", " ")
        reason_groups = (
            (
                ("runtime busy", "accion activa", "already active"),
                "Todavia estoy terminando la accion anterior.",
            ),
            (
                ("scan", "inventory", "inventario", "perception"),
                "Necesito mirar el entorno antes de moverme hacia ese objeto.",
            ),
            (
                ("object not", "objeto no", "target not", "desconocido"),
                "No encuentro ese objeto ahora mismo.",
            ),
            (
                ("geofence", "fuera de la zona", "outside"),
                "Ese destino queda fuera de la zona de trabajo.",
            ),
            (
                ("localization", "tf ", "transform", "nav2", "odometr"),
                "No tengo una posicion suficientemente fiable para moverme.",
            ),
            (
                ("obstacle", "clearance", "lidar", "costmap"),
                "No hay espacio suficiente para hacerlo con seguridad.",
            ),
            (
                ("arm", "moveit", "d1", "gripper"),
                "El brazo no esta preparado para esa accion.",
            ),
            (
                ("mode", "hardware", "profile", "allowlist", "unavailable"),
                "Esa accion no esta disponible en este modo.",
            ),
        )
        for tokens, public_reason in reason_groups:
            if any(token in normalized for token in tokens):
                return public_reason
        return "La accion no esta disponible en este momento."

    def for_unknown_intent(self) -> str:
        return "No he entendido. Puedes pedirme que mire que hay o haga una foto."

    def for_replayed_command(self, command_text: str) -> str:
        return (
            f"Recupero la ultima orden: {command_text}. "
            "Di 'si' para repetirla o 'no' para descartarla."
        )
