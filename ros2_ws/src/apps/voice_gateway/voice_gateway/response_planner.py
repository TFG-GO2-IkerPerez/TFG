from __future__ import annotations

from typing import Any

from intent_parser import CommandAction, HighLevelCommand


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
            return "Voy a revisar mi estado y te cuento lo que encuentre."
        if command.action == CommandAction.TAKE_SNAPSHOT:
            return "Voy a preparar una foto y te avisare cuando este lista."
        if command.action == CommandAction.STOP:
            return "Voy a solicitar la parada y te mantendre informado del estado."
        if command.action == CommandAction.GUIDED_DEMO_ROUTE:
            return "Preparare el recorrido y te dire cual es el siguiente paso."
        if command.action == CommandAction.CONTINUE_GUIDED_ROUTE:
            return "Preparare el siguiente tramo y te avisare antes de continuar."
        if command.action == CommandAction.PUSH_OBJECT:
            return self._action_with_object(
                "Preparare un empujon suave", command, "sobre"
            )
        if command.action == CommandAction.GRASP_OBJECT:
            return self._action_with_object("Dejare listo el agarre", command, "de")
        if command.action == CommandAction.PRESS_BUTTON:
            return self._action_with_object("Preparare la pulsacion", command, "de")
        if command.target.value == "base":
            return "Voy a preparar el movimiento y te avisare antes de continuar."
        if command.target.value == "arm":
            return "Dejare listo el brazo y te avisare antes de continuar."
        return "Voy a preparar la tarea y te avisare del siguiente paso."

    def for_confirmation(
        self, action: str | None, target_descriptor: str | None
    ) -> str:
        target = self._safe_target_descriptor(target_descriptor)
        responses = {
            "push": f"Preparare un empujon suave sobre {target}. Te avisare antes de continuar.",
            "hold": f"Dejare listo el agarre de {target}. Te avisare antes de continuar.",
            "press": f"Preparare una pulsacion sobre {target}. Te avisare antes de continuar.",
            "go": f"Preparare el movimiento hacia {target}. Te avisare antes de continuar.",
            "approach": f"Preparare la aproximacion a {target}. Te avisare antes de continuar.",
            "inspect": f"Preparare la inspeccion de {target}. Te avisare antes de continuar.",
        }
        response = responses.get(
            action,
            "He entendido la accion. Te avisare del siguiente paso.",
        )
        return response

    def for_blocked(self, safety_payload: dict[str, Any] | None) -> str:
        reason = safety_payload.get("reason") if safety_payload else None
        return f"No puedo hacerlo ahora. {self._public_block_reason(reason)}"

    def _action_with_object(
        self, action: str, command: HighLevelCommand, preposition: str
    ) -> str:
        object_phrase = self._object_phrase(command.parameters)
        detail = f" {preposition} {object_phrase}" if object_phrase else ""
        return f"{action}{detail}. Te avisare antes de continuar."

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
        return cls._public_text(target_descriptor) or "el objetivo indicado"

    @staticmethod
    def _public_block_reason(reason: object) -> str:
        raw = str(reason or "").strip()
        normalized = raw.lower().replace("_", " ")
        reason_groups = (
            (
                ("runtime busy", "accion activa", "already active"),
                "Estoy terminando la accion anterior. Puedes esperar un momento o pedirme el estado.",
            ),
            (
                ("scan", "inventory", "inventario", "perception"),
                "Necesito mirar el entorno antes de acercarme a ese objeto. Puedes pedirme una foto.",
            ),
            (
                ("object not", "objeto no", "target not", "desconocido"),
                "No localizo ese objeto ahora. Puedes indicarme otro o pedirme que mire alrededor.",
            ),
            (
                ("geofence", "fuera de la zona", "outside"),
                "Ese destino queda fuera de la zona disponible. Puedes indicarme otro lugar.",
            ),
            (
                ("localization", "tf ", "transform", "nav2", "odometr"),
                "No tengo una posicion suficientemente fiable para moverme. Puedes pedirme el estado.",
            ),
            (
                ("obstacle", "clearance", "lidar", "costmap"),
                "No tengo espacio suficiente para hacerlo. Podemos probar con otra ubicacion.",
            ),
            (
                ("arm", "moveit", "d1", "gripper"),
                "El brazo no esta listo para esa accion. Puedes pedirme que lo deje preparado.",
            ),
            (
                ("mode", "hardware", "profile", "allowlist", "unavailable"),
                "Esa accion no esta disponible ahora. Puedes pedirme el estado o elegir otra tarea.",
            ),
        )
        for tokens, public_reason in reason_groups:
            if any(token in normalized for token in tokens):
                return public_reason
        return "La accion no esta disponible ahora. Puedes probar con otra tarea o pedirme el estado."

    def for_unknown_intent(self) -> str:
        return (
            "No he entendido del todo. Puedes pedirme una foto o que revise mi estado."
        )

    def for_replayed_command(self, command_text: str) -> str:
        return (
            f"Recupero la ultima orden: {command_text}. "
            "Di 'si' para repetirla o 'no' para descartarla."
        )
