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
            return "Voy a revisar mi estado y las capacidades disponibles."
        if command.action == CommandAction.TAKE_SNAPSHOT:
            return "Voy a capturar una imagen sin mover el robot."
        if command.action == CommandAction.STOP:
            return "Parada recibida. Detengo cualquier accion pendiente."
        if command.action == CommandAction.GUIDED_DEMO_ROUTE:
            return (
                "Preparare un recorrido interactivo. Me detendre en cada objetivo "
                "y esperare tu decision antes de continuar."
            )
        if command.action == CommandAction.CONTINUE_GUIDED_ROUTE:
            return "Preparare el siguiente tramo del recorrido guiado."
        if command.action == CommandAction.PUSH_OBJECT:
            return (
                "Entendido. Preparare un empuje suave y acotado sobre el objeto. "
                "Lo envio solo si seguridad y confirmacion lo permiten."
            )
        if command.action == CommandAction.GRASP_OBJECT:
            return (
                "Preparare el agarre suave con el brazo sobre el objeto validado. "
                "No lo ejecutare sin perfil de brazo y confirmacion."
            )
        if command.action == CommandAction.PRESS_BUTTON:
            return "Preparare un unico pulsado sobre el boton de demostracion."
        if command.target.value == "base":
            return (
                "He entendido una accion de movimiento. La dejo como candidata; "
                "mantendre velocidad limitada y esperare confirmacion si procede."
            )
        if command.target.value == "arm":
            return (
                "He entendido una accion de brazo. La preparo, pero solo se ejecutara "
                "si el perfil y la seguridad lo permiten."
            )
        return "He interpretado la tarea y la paso por la capa de seguridad."

    def for_confirmation(
        self, action: str | None, target_descriptor: str | None
    ) -> str:
        target = target_descriptor or "el objetivo indicado"
        responses = {
            "push": (
                f"Entendido: preparare un empuje suave sobre {target}. "
                "La parada seguira disponible durante toda la accion."
            ),
            "hold": (
                f"Confirmado: preparare el agarre de {target} con fuerza suave "
                "y sin desplazar la base."
            ),
            "press": "Confirmado: preparare un unico pulsado sobre el boton conocido.",
            "go": f"Destino confirmado: preparare la navegacion hacia {target}.",
            "approach": (
                f"Aproximacion confirmada: mantendre distancia de observacion ante {target}."
            ),
            "inspect": (
                f"Inspeccion confirmada para {target}; registrare el resultado al terminar."
            ),
        }
        response = responses.get(
            action,
            "Confirmacion recibida. La accion queda preparada y mantiene todos "
            "los controles de seguridad activos.",
        )
        return (
            f"{response} Usa el boton de ejecucion para autorizar el envio al runtime."
        )

    def for_blocked(self, safety_payload: dict[str, Any] | None) -> str:
        reason = safety_payload.get("reason") if safety_payload else None
        return (
            "No puedo ejecutar esa accion en el estado actual. "
            f"{reason or 'La politica de seguridad la ha bloqueado.'} "
            "Puedo proponerte una alternativa de solo lectura o pedir una confirmacion valida."
        )

    def for_unknown_intent(self) -> str:
        return (
            "No he entendido una tarea concreta dentro del contrato seguro. "
            "Dime si quieres que escanee, haga una foto, te diga el estado o "
            "me acerque a un objeto detectado."
        )

    def for_replayed_command(self, command_text: str) -> str:
        return (
            f"Recupero la ultima orden: {command_text}. "
            "La dejo como candidato; confirma con si, vale o el boton de ejecucion."
        )
