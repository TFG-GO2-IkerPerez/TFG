from __future__ import annotations

import threading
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
    "inspection zone": "zona de inspeccion",
    "marker": "marcador",
    "obstacle": "obstaculo",
    "person": "persona",
    "soft object": "objeto blando",
    "tool": "herramienta",
    "tray": "bandeja",
}
_LOCATION_LABELS = {
    "charging_station": "la estacion de carga",
    "inspection_station": "la zona de inspeccion",
    "pickup_station": "el punto de recogida",
    "safe_zone": "la zona segura",
    "yellow_target": "el objetivo amarillo",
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

    def __init__(self) -> None:
        self._held_object_lock = threading.RLock()
        self._last_held_object: str | None = None

    def for_command(self, command: HighLevelCommand) -> str:
        if command.action == CommandAction.UNKNOWN:
            return self.for_unknown_intent()
        if command.action in {CommandAction.REPORT_STATUS, CommandAction.STATUS}:
            return self._intent_response(
                command,
                "conocer mi situacion actual",
                "Voy a consultar los datos disponibles y te dire solo lo confirmado.",
            )
        if command.action == CommandAction.TAKE_SNAPSHOT:
            object_phrase = self._object_phrase(command.parameters)
            intent = (
                f"hacer una foto de {object_phrase}"
                if object_phrase
                else "hacer una foto"
            )
            return self._intent_response(
                command,
                intent,
                "Voy a hacerla y te avisare cuando la imagen este guardada.",
            )
        if command.action == CommandAction.STOP:
            return self._intent_response(
                command,
                "detenerme",
                "Voy a solicitar la parada y te confirmare cuando sea efectiva.",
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
        if command.action == CommandAction.EXPLORE_ENVIRONMENT:
            return self._intent_response(
                command,
                "explorar el entorno",
                "Recorrere las zonas disponibles y te contare solo lo que confirme.",
            )
        if command.action == CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE:
            return self._intent_response(
                command,
                "detener la tarea y volver a la zona segura",
                "Primero confirmare la parada y despues te avisare al llegar.",
            )
        if command.action == CommandAction.GRIPPER_OPEN:
            return self._intent_response(
                command,
                "abrir la pinza",
                "La abrire y te confirmare cuando quede liberada.",
            )
        if command.action == CommandAction.GRIPPER_CLOSE:
            return self._intent_response(
                command,
                "cerrar la pinza",
                "La cerrare y te confirmare cuando termine.",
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
        if command.action == CommandAction.INSPECT:
            return self._action_with_object(
                "inspeccionar", command, "", "la inspeccion"
            )
        if command.target.value == "base":
            location = self._location_phrase(command.parameters)
            return self._intent_response(
                command,
                phrasebook.action_intent(command.action.value, target=location),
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
        preparations = {
            "go": "Preparare el desplazamiento y te avisare antes de moverme.",
            "approach": (
                "Preparare el acercamiento sin tocar el objetivo y te avisare "
                "antes de moverme."
            ),
            "inspect": (
                "Preparare una inspeccion sin contacto y te contare lo que observe."
            ),
        }
        return phrasebook.acknowledge_intent(
            intent,
            preparations.get(
                action,
                "Voy a preparar la accion y te avisare antes de continuar.",
            ),
            key=f"confirmation:{action or 'unknown'}:{target}",
        )

    def for_blocked(self, safety_payload: dict[str, Any] | None) -> str:
        reason = safety_payload.get("reason") if safety_payload else None
        return self.for_blocked_reason(reason)

    def for_blocked_reason(self, reason: object) -> str:
        explanation, next_action = self._public_block_context(reason)
        return phrasebook.blocked_response(
            explanation,
            next_action,
            key=f"blocked:{str(reason or 'unknown').lower()}",
        )

    def for_action_state(self, action_state: dict[str, Any] | None) -> str:
        payload = action_state if isinstance(action_state, dict) else {}
        phase = str(payload.get("phase") or "").strip().lower()
        action = str(payload.get("action") or "").strip().lower()
        released_object = self._released_object_from_transition(
            payload,
            phase=phase,
            action=action,
        )
        if released_object:
            return (
                f"He posado {released_object} con cuidado. "
                "Su posicion en el entorno ya esta actualizada."
            )
        if phase == "completed" and action == "stop":
            return "Ya me he detenido. Puedes darme otra orden."
        if phase == "completed" and action == "emergency_abort_to_safe_zone":
            return (
                "He detenido la tarea y ya estoy en la zona segura. "
                "Puedes indicarme que hacemos ahora."
            )
        if phase == "completed" and action == "return_home":
            return (
                "He llegado a la zona segura y estoy detenido. "
                "Puedes indicarme la siguiente tarea."
            )
        if phase == "canceled":
            if action == "stop":
                return (
                    "Me he detenido y la tarea anterior ya no continuara. "
                    "Puedes darme otra orden."
                )
            if action == "emergency_abort_to_safe_zone":
                return (
                    "He detenido la tarea, pero no he llegado a la zona segura "
                    "porque no encontre una ruta libre. Me quedo detenido y puedo "
                    "volver a intentarlo cuando me lo indiques."
                )
            if action == "return_home":
                return (
                    "No he podido completar la vuelta a la zona segura. "
                    "Me quedo detenido y puedo probar otro acceso cuando me lo indiques."
                )
            return (
                "La tarea anterior ha quedado cancelada. "
                "Estoy disponible para una orden nueva."
            )
        if phase in {"blocked", "failed"}:
            if action in {"return_home", "emergency_abort_to_safe_zone"}:
                return (
                    "No he encontrado una ruta libre para llegar a la zona segura. "
                    "Me quedo detenido y puedo probar otro acceso cuando me lo indiques."
                )
            return self.for_blocked_reason(
                payload.get("reason") or payload.get("message")
            )
        return phrasebook.action_state_response(
            payload,
        )

    def for_perception_catalog_fallback(
        self, current_response: str | None = None
    ) -> str:
        notice = (
            "Ahora mismo no puedo renovar la vista con la camara, pero en esta "
            "simulacion puedo continuar con la posicion conocida del objeto. "
            "Si algo ha cambiado de lugar, pideme que vuelva a mirar."
        )
        prefix = " ".join(str(current_response or "").strip().split())
        return f"{prefix} {notice}".strip()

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

    @classmethod
    def _location_phrase(cls, parameters: dict[str, Any]) -> str | None:
        location = cls._public_text(parameters.get("location_name"))
        if not location:
            return None
        normalized = location.lower().replace("-", "_")
        return _LOCATION_LABELS.get(normalized, location)

    @staticmethod
    def _object_label(value: str | None) -> str | None:
        if not value:
            return None
        normalized = value.lower().replace("_", " ").replace("-", " ")
        normalized = " ".join(normalized.split())
        for prefix in ("discovery ", "semantic ", "simulation ", "sim ", "mock "):
            if normalized.startswith(prefix):
                normalized = normalized[len(prefix) :]
                break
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
                (
                    "yolo",
                    "catalog fallback",
                    "catalogo conocido",
                    "simulation catalog",
                    "detector unavailable",
                    "vision fallback",
                ),
                "Ahora mismo no puedo renovar la vista con la camara.",
                (
                    "En simulacion puedo usar la posicion conocida; si el objeto "
                    "se ha movido, pideme que vuelva a mirar."
                ),
            ),
            (
                (
                    "push corridor blocked",
                    "push no space",
                    "no hay espacio libre suficiente para empujar",
                    "sin espacio para empujar",
                ),
                "No hay espacio libre suficiente para dar ese empujon con seguridad.",
                "Puedo acercarme sin tocar el objeto o probar desde otra posicion.",
            ),
            (
                (
                    "not localized",
                    "unlocalized",
                    "present but unlocalized",
                    "no localizado",
                    "sin posicion fiable",
                    "deteccion 2d",
                    "no autoriza coordenadas",
                    "necesita validacion espacial",
                ),
                "Veo el objeto, pero todavia no tengo una posicion fiable para moverme hacia el.",
                "Pideme que vuelva a mirar y localizare su posicion antes de acercarme.",
            ),
            (
                (
                    "recovery to home started",
                    "home recovery started",
                    "return home started after no progress",
                    "recuperacion a casa iniciada",
                ),
                (
                    "El recorrido se ha quedado sin avance. Lo he detenido y ya "
                    "estoy volviendo a la zona segura."
                ),
                "Te avisare en cuanto llegue o si necesito probar otro acceso.",
            ),
            (
                (
                    "no progress",
                    "sin progreso",
                    "no he detectado progreso",
                    "no ha progresado",
                ),
                "El recorrido se ha quedado sin avance y lo he detenido.",
                "Puedo probar otra ruta o volver a la zona segura.",
            ),
            (
                (
                    "no hay ruta libre a zona segura",
                    "recuperacion fallida",
                    "recovery failed",
                    "safe stop",
                ),
                "No he encontrado una ruta libre para volver a la zona segura.",
                "Me quedo detenido y puedo volver a intentarlo cuando me lo indiques.",
            ),
            (
                ("runtime busy", "accion activa", "already active"),
                "Estoy terminando la accion anterior.",
                "Espera unos segundos o pideme que pare si necesitas interrumpirla.",
            ),
            (
                ("scan", "inventory", "inventario", "perception"),
                "Necesito mirar el entorno antes de acercarme a ese objeto.",
                "Pideme que mire alrededor y vuelve a indicarme el objeto.",
            ),
            (
                (
                    "destination not",
                    "destination missing",
                    "destination unavailable",
                    "destino no",
                    "destino ausente",
                    "location not",
                    "waypoint not",
                    "goal not",
                ),
                "No tengo ese lugar disponible en este escenario.",
                "Puedes indicarme otra zona o pedirme que vuelva a casa.",
            ),
            (
                ("object not", "objeto no", "target not", "desconocido"),
                "No localizo ese objeto ahora.",
                "Describe su color o su tipo, o pideme que mire alrededor.",
            ),
            (
                ("geofence", "fuera de la zona", "outside"),
                "Ese destino queda fuera de la zona disponible.",
                "Puedes indicarme otro lugar.",
            ),
            (
                ("localization", "tf ", "transform", "nav2", "odometr"),
                "No tengo una posicion suficientemente fiable para moverme.",
                "Pideme que compruebe mi posicion y vuelve a indicar el destino.",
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
                "Pideme que enumere las tareas disponibles.",
            ),
        )
        for tokens, explanation, next_action in reason_groups:
            if any(token in normalized for token in tokens):
                return explanation, next_action
        return (
            "La accion no esta disponible ahora.",
            "Prueba con una foto o pideme las tareas disponibles.",
        )

    def _released_object_from_transition(
        self,
        payload: dict[str, Any],
        *,
        phase: str,
        action: str,
    ) -> str | None:
        held_value = payload.get("held_object")
        held_object = (
            str(held_value).strip()
            if held_value is not None and str(held_value).strip()
            else None
        )
        with self._held_object_lock:
            previous = self._last_held_object
            if held_object:
                self._last_held_object = held_object
                return None
            released = (
                previous
                if phase == "completed" and action in {"gripper_open", "release_object"}
                else None
            )
            if released:
                self._last_held_object = None
        return self._natural_object_from_runtime_key(released) if released else None

    @classmethod
    def _natural_object_from_runtime_key(cls, value: str) -> str:
        tokens = [
            token
            for token in value.lower().replace("-", "_").split("_")
            if token and not token.isdigit()
        ]
        object_class = next(
            (token for token in tokens if token in _OBJECT_LABELS), None
        )
        color = next((token for token in tokens if token in _COLOR_LABELS), None)
        phrase = cls._object_phrase(
            {
                "object_class": object_class or value,
                "color": color,
            }
        )
        return phrase or "el objeto"

    @classmethod
    def _public_block_reason(cls, reason: object) -> str:
        explanation, next_action = cls._public_block_context(reason)
        return f"{explanation} {next_action}"

    def for_unknown_intent(self) -> str:
        return (
            "No he entendido que accion quieres. Dimela con un objetivo concreto: "
            "por ejemplo, 'haz una foto', 'inspecciona la botella' o "
            "'acercate a la pelota'."
        )

    def for_replayed_command(self, command_text: str) -> str:
        return (
            f"Recupero la ultima orden: {command_text}. "
            "Di 'si' para repetirla o 'no' para descartarla."
        )
