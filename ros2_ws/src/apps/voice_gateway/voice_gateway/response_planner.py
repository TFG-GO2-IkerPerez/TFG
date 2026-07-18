from __future__ import annotations

from typing import Any

from intent_parser import CommandAction, HighLevelCommand
from task_manager import phrasebook


_OBJECT_LABELS = {
    "backpack": "mochila",
    "ball": "pelota",
    "bottle": "botella",
    "button": "boton",
    "box": "caja",
    "chair": "silla",
    "cone": "cono",
    "cube": "cubo",
    "cup": "taza",
    "marker": "marcador",
    "person": "persona con ropa",
}
_COLOR_LABELS = {
    "blue": "azul",
    "gray": "gris",
    "green": "verde",
    "orange": "naranja",
    "red": "rojo",
    "yellow": "amarillo",
    "white": "blanco",
    "black": "negro",
}
_FEMININE_COLOR_LABELS = {
    "red": "roja",
    "yellow": "amarilla",
    "white": "blanca",
    "black": "negra",
}
_MASCULINE_OBJECTS = {"boton", "cubo", "marcador", "objeto"}


class DialogueResponsePlanner:
    """Closed response planner for HRI text shown/spoken to the operator.

    This module formats user-facing dialogue only. It does not parse, authorize,
    dispatch or observe ROS state.
    """

    def for_command(self, command: HighLevelCommand) -> str:
        if command.action in {CommandAction.REPORT_STATUS, CommandAction.STATUS}:
            return self._intent_response(
                command,
                "revisar mi estado",
                "Voy a comprobarlo y te cuento lo que encuentre.",
            )
        if command.action == CommandAction.TAKE_SNAPSHOT:
            return self._intent_response(
                command,
                "hacer una foto",
                "Voy a prepararla y te avisare cuando el estado confirme el resultado.",
            )
        if command.action == CommandAction.STOP:
            return self._intent_response(
                command,
                "detenerme",
                "Voy a solicitar la parada y te mantendre informado del estado.",
            )
        if command.action == CommandAction.GUIDED_DEMO_ROUTE:
            return self._intent_response(
                command,
                "hacer el recorrido guiado",
                "Preparare el primer tramo y te dire cual es el siguiente paso.",
            )
        if command.action == CommandAction.CONTINUE_GUIDED_ROUTE:
            return self._intent_response(
                command,
                "seguir con el recorrido guiado",
                "Preparare el siguiente tramo y te avisare antes de continuar.",
            )
        if command.action == CommandAction.PUSH_OBJECT:
            return self._action_with_object(
                "dar un empujon suave", command, "sobre", "el empujon"
            )
        if command.action == CommandAction.GRASP_OBJECT:
            return self._action_with_object(
                "coger con cuidado", command, "", "el agarre"
            )
        if command.action == CommandAction.PRESS_BUTTON:
            return self._action_with_object("pulsar", command, "", "la pulsacion")
        if command.target.value == "base":
            return self._intent_response(
                command,
                phrasebook.action_intent(command.action.value),
                "Voy a preparar el movimiento y te avisare antes de continuar.",
            )
        if command.target.value == "arm":
            return self._intent_response(
                command,
                phrasebook.action_intent(command.action.value),
                "Voy a preparar el brazo y te avisare antes de continuar.",
            )
        return self._intent_response(
            command,
            phrasebook.action_intent(command.action.value),
            "Voy a preparar la tarea y te avisare del siguiente paso.",
        )

    def for_confirmation(
        self, action: str | None, target_descriptor: str | None
    ) -> str:
        target = self._safe_target_descriptor(target_descriptor)
        intents = {
            "push": f"dar un empujon suave sobre {target}",
            "hold": f"coger con cuidado {target}",
            "press": f"pulsar {target}",
            "go": f"ir hacia {target}",
            "approach": f"acercarme a {target}",
            "inspect": f"inspeccionar {target}",
        }
        intent = intents.get(action, "realizar la accion indicada")
        return phrasebook.acknowledge_intent(
            intent,
            "Voy a prepararla y te avisare antes de continuar.",
            key=f"confirmation:{action or 'unknown'}:{target}",
        )

    def for_blocked(self, safety_payload: dict[str, Any] | None) -> str:
        reason = safety_payload.get("reason") if safety_payload else None
        explanation, next_action = self._public_block_context(reason)
        return phrasebook.blocked_response(
            explanation,
            next_action,
            key=f"blocked:{str(reason or 'unknown').lower()}",
        )

    def for_action_state(self, action_state: dict[str, Any] | None) -> str:
        payload = action_state if isinstance(action_state, dict) else {}
        blocked_explanation = None
        if str(payload.get("phase") or "").strip().lower() == "blocked":
            raw_reason = payload.get("reason") or payload.get("message")
            blocked_explanation, _ = self._public_block_context(raw_reason)
        return phrasebook.action_state_response(
            payload,
            blocked_explanation=blocked_explanation,
        )

    @staticmethod
    def _intent_response(
        command: HighLevelCommand,
        intent: str,
        progress: str,
    ) -> str:
        return phrasebook.acknowledge_intent(
            intent,
            progress,
            key=command.normalized_text or command.action.value,
        )

    def _action_with_object(
        self,
        intent: str,
        command: HighLevelCommand,
        preposition: str,
        preparation: str,
    ) -> str:
        object_phrase = self._object_phrase(command.parameters)
        separator = f" {preposition}" if preposition else ""
        detail = f"{separator} {object_phrase}" if object_phrase else " el objeto"
        return self._intent_response(
            command,
            f"{intent}{detail}",
            f"Voy a preparar {preparation} y te avisare antes de continuar.",
        )

    @classmethod
    def _object_phrase(cls, parameters: dict[str, Any]) -> str | None:
        label = cls._public_text(parameters.get("label"))
        object_class = cls._public_text(parameters.get("object_class"))
        color = cls._public_text(parameters.get("color"))
        noun = cls._object_label(label or object_class)
        if not noun:
            return None
        first_word = noun.split()[0]
        color_label = _COLOR_LABELS.get(color, color) if color else None
        if color and first_word not in _MASCULINE_OBJECTS:
            color_label = _FEMININE_COLOR_LABELS.get(color, color_label)
        descriptor = noun
        if color_label and color_label not in descriptor.split():
            descriptor = f"{descriptor} {color_label}"
        article = "el" if first_word in _MASCULINE_OBJECTS else "la"
        return f"{article} {descriptor}"

    @staticmethod
    def _object_label(value: str | None) -> str | None:
        if not value:
            return None
        normalized = value.lower().replace("_", " ")
        return _OBJECT_LABELS.get(normalized, normalized)

    @staticmethod
    def _public_text(value: object) -> str | None:
        if not isinstance(value, str):
            return None
        text = " ".join(value.strip().split())
        lowered = text.lower()
        if not text or any(
            marker in lowered
            for marker in ("object_id", "target_id", "operator_", "id=")
        ):
            return None
        if "_" in text and any(char.isdigit() for char in text):
            return None
        return text

    @classmethod
    def _safe_target_descriptor(cls, target_descriptor: str | None) -> str:
        public = cls._public_text(target_descriptor)
        return phrasebook.humanize_entity(public, fallback="el objetivo indicado")

    @staticmethod
    def _public_block_context(reason: object) -> tuple[str, str]:
        raw = str(reason or "").strip()
        normalized = raw.lower().replace("_", " ")
        reason_groups = (
            (
                ("runtime busy", "accion activa", "already active"),
                "Estoy terminando la accion anterior.",
                "Puedes esperar un momento o pedirme el estado.",
            ),
            (
                ("scan", "inventory", "inventario", "perception"),
                "Necesito mirar el entorno antes de acercarme a ese objeto.",
                "Puedes pedirme una foto.",
            ),
            (
                ("object not", "objeto no", "target not", "desconocido"),
                "No localizo ese objeto ahora.",
                "Puedes indicarme otro o pedirme que mire alrededor.",
            ),
            (
                ("geofence", "fuera de la zona", "outside"),
                "Ese destino queda fuera de la zona disponible.",
                "Puedes indicarme otro lugar.",
            ),
            (
                ("localization", "tf ", "transform", "nav2", "odometr"),
                "No tengo una posicion suficientemente fiable para moverme.",
                "Puedes pedirme el estado.",
            ),
            (
                ("obstacle", "clearance", "lidar", "costmap"),
                "No tengo espacio suficiente para hacerlo.",
                "Podemos probar con otra ubicacion.",
            ),
            (
                ("arm", "moveit", "d1", "gripper"),
                "El brazo no esta listo para esa accion.",
                "Puedes pedirme que lo deje preparado.",
            ),
            (
                ("mode", "hardware", "profile", "allowlist", "unavailable"),
                "Esa accion no esta disponible ahora.",
                "Puedes pedirme el estado o elegir otra tarea.",
            ),
        )
        for tokens, explanation, next_action in reason_groups:
            if any(token in normalized for token in tokens):
                return explanation, next_action
        return (
            "La accion no esta disponible ahora.",
            "Puedes probar con otra tarea o pedirme el estado.",
        )

    @classmethod
    def _public_block_reason(cls, reason: object) -> str:
        explanation, next_action = cls._public_block_context(reason)
        return f"{explanation} {next_action}"

    def for_unknown_intent(self) -> str:
        return (
            "No he entendido del todo. Puedes pedirme una foto o que revise mi estado."
        )

    def for_replayed_command(self, command_text: str) -> str:
        return (
            f"Recupero la ultima orden: {command_text}. "
            "Di 'si' para repetirla o 'no' para descartarla."
        )
