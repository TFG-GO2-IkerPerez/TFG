from __future__ import annotations

import json

from intent_parser import CommandAction, HighLevelCommand

from . import phrasebook
from .manager import CommandOutcome

# Confirmacion rica por accion aceptada: el robot nombra la tarea y sugiere
# proximos pasos coherentes. Las acciones largas solo confirman que han empezado.
EXECUTED_ACTION_MESSAGES: dict[CommandAction, str] = {
    CommandAction.MOVE_FORWARD: (
        "Orden recibida: avanzo en linea recta con cuidado. Te aviso cuando el "
        "movimiento termine."
    ),
    CommandAction.MOVE_BACKWARD: (
        "Orden recibida: retrocedo con cuidado y distancia acotada. Te aviso al "
        "quedar detenido."
    ),
    CommandAction.TURN_LEFT: (
        "Orden recibida: giro a la izquierda con velocidad limitada. Te aviso "
        "cuando termine de orientarme."
    ),
    CommandAction.TURN_RIGHT: (
        "Orden recibida: giro a la derecha con velocidad limitada. Te aviso "
        "cuando termine de orientarme."
    ),
    CommandAction.GO_TO_POSE: (
        "Orden recibida: voy al punto indicado. Te avisare cuando llegue y entonces "
        "podras inspeccionar, sacar una foto o elegir otro destino."
    ),
    CommandAction.RETURN_HOME: (
        "Orden recibida: vuelvo a la zona segura por una ruta viable. Te avisare "
        "cuando llegue."
    ),
    CommandAction.APPROACH_MARKER: (
        "Orden recibida: me acerco al marcador indicado. Al llegar podre "
        "inspeccionarlo, fotografiarlo o seguir a otro objetivo."
    ),
    CommandAction.FIND_VISUAL_TARGET: (
        "Orden recibida: busco el objetivo visual y voy a su punto de observacion. "
        "Te avisare cuando lo tenga encarado."
    ),
    CommandAction.PATROL_ROUTE: (
        "Orden recibida: inicio la ruta de patrulla. Ire informando al completar "
        "cada tramo y al terminar la ronda."
    ),
    CommandAction.PATROL_HAZARDOUS_ZONES: (
        "Orden recibida: inicio la ronda por zonas de riesgo con tiempos de espera "
        "controlados y retorno seguro."
    ),
    CommandAction.EXPLORE_ENVIRONMENT: (
        "Orden recibida: comienzo la exploracion del entorno. Te avisare cuando "
        "complete la ruta o si aparece un bloqueo."
    ),
    CommandAction.GUIDED_DEMO_ROUTE: (
        "Inicio el recorrido guiado y me detendre en cada objetivo para ofrecer "
        "solo las acciones compatibles con ese elemento."
    ),
    CommandAction.CONTINUE_GUIDED_ROUTE: (
        "Continuo hacia el siguiente objetivo del recorrido guiado."
    ),
    CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE: (
        "Emergencia recibida: cancelo la tarea activa, detengo movimiento y vuelvo "
        "a zona segura por el repliegue disponible."
    ),
    CommandAction.INSPECT_HAZARD_ZONE: (
        "Orden recibida: voy a la zona de riesgo para revisarla con cuidado. Te "
        "avisare al llegar y podre ofrecerte una foto, el regreso o continuar."
    ),
    CommandAction.GO_TO_CHARGING_STATION: (
        "Orden recibida: voy a la estacion de carga. Te avisare cuando quede "
        "colocado en la zona de carga."
    ),
    CommandAction.STOP: (
        "He recibido la orden de parada. Voy a detenerme y te confirmare cuando "
        "la tarea haya quedado cancelada."
    ),
    CommandAction.ARM_READY: (
        "Orden recibida: voy a desplegar el brazo. Te avisare cuando "
        "quede preparado para interactuar."
    ),
    CommandAction.ARM_STOW: (
        "Orden recibida: voy a recoger el brazo. Te avisare cuando " "quede replegado."
    ),
    CommandAction.GRIPPER_OPEN: (
        "Orden recibida: voy a abrir la pinza. Te confirmare cuando termine."
    ),
    CommandAction.GRIPPER_CLOSE: (
        "Orden recibida: voy a cerrar la pinza con suavidad. Te confirmare el resultado."
    ),
    CommandAction.INSPECT: (
        "Orden recibida: voy a revisar el objetivo sin contacto. Te contare lo que encuentre."
    ),
    CommandAction.INSPECT_MARKER: (
        "Orden recibida: voy a revisar el marcador. Te avisare cuando termine."
    ),
    CommandAction.PICK_MARKER_OBJECT: (
        "Orden recibida: voy a acercarme y preparar la recogida del objeto. "
        "Te avisare cuando termine."
    ),
    CommandAction.PUSH_OBJECT: (
        "Preparo un empuje suave y acotado sobre el objeto indicado. Despues puedo "
        "inspeccionarlo, fotografiarlo o continuar con otra tarea."
    ),
    CommandAction.GRASP_OBJECT: (
        "Preparo un agarre suave con el brazo sobre el objeto indicado. Despues "
        "puedo transportarlo, soltarlo o inspeccionarlo."
    ),
    CommandAction.PRESS_BUTTON: (
        "Preparo un unico pulsado suave sobre el boton de demostracion autorizado."
    ),
    CommandAction.TAKE_SNAPSHOT: (
        "Orden recibida: voy a tomar la foto y te avisare cuando este guardada."
    ),
    CommandAction.STATUS: (
        "Voy a revisar mi estado y te cuento enseguida que estoy haciendo."
    ),
    CommandAction.REPORT_STATUS: (
        "Voy a revisar mi estado y te cuento enseguida que estoy haciendo."
    ),
}


def dump_parameters(command: HighLevelCommand) -> str:
    return json.dumps(command.parameters, ensure_ascii=False, sort_keys=True)


def dump_execution(outcome: CommandOutcome) -> str:
    return json.dumps(outcome.execution or {}, ensure_ascii=False, sort_keys=True)


def build_outcome_message(command: HighLevelCommand, outcome: CommandOutcome) -> str:
    if not outcome.safety.allowed:
        return (
            outcome.safety.reason or "Comando bloqueado por el supervisor de seguridad."
        )

    if outcome.requires_confirmation:
        return (
            outcome.safety.reason
            or "Se requiere confirmacion manual antes de ejecutar."
        )

    if outcome.executed:
        execution = outcome.execution if isinstance(outcome.execution, dict) else {}
        if (
            execution.get("mode") == "hardware"
            and execution.get("transport") == "ros2_topic"
        ):
            return (
                "Orden validada y puesta en marcha. El movimiento aun no ha "
                "terminado; te avisare cuando este listo para continuar."
            )
        canonical = EXECUTED_ACTION_MESSAGES.get(command.action)
        if canonical is None:
            return "He recibido la tarea y voy a realizarla. Te avisare cuando termine."
        # Variacion natural: a veces la frase concreta de la accion, a veces una
        # generica del mismo estilo (clave estable = texto de la orden). Las
        # acciones largas conservan el estilo "Orden recibida" (sin anunciar fin).
        return phrasebook.execution_confirmation(
            command.action.value,
            key=command.normalized_text or command.action.value,
            canonical=canonical,
        )

    return "He recibido la orden. Dime si quieres que haga algo mas."
