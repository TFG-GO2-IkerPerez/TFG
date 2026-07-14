from __future__ import annotations

import json

from intent_parser import CommandAction, HighLevelCommand

from . import phrasebook
from .manager import CommandOutcome

# Confirmacion rica por accion aceptada: en vez de "Ejecutado X sobre Y" (sosa y
# repetida), el robot nombra la tarea y sugiere proximos pasos coherentes. Para
# acciones que terminan por action_state, este mensaje NO debe anunciar llegada:
# solo confirma que la orden entro al runtime.
EXECUTED_ACTION_MESSAGES: dict[CommandAction, str] = {
    CommandAction.MOVE_FORWARD: (
        "Orden recibida: avanzo en linea recta con control por odometria. Te aviso "
        "cuando el movimiento termine."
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
        "Orden recibida: navego al punto indicado con Nav2. Te avisare cuando "
        "llegue y entonces podras inspeccionar, sacar foto o elegir otro destino."
    ),
    CommandAction.RETURN_HOME: (
        "Orden recibida: vuelvo a la zona segura por una ruta viable. Te avisare "
        "cuando quede en base."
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
        "Orden recibida: navego a la zona de riesgo para inspeccion mock. Te "
        "avisare al llegar antes de proponer foto, retorno o continuacion."
    ),
    CommandAction.GO_TO_CHARGING_STATION: (
        "Orden recibida: voy a la estacion de carga. Te avisare cuando quede "
        "colocado en la zona de carga."
    ),
    CommandAction.STOP: (
        "Detenido. Dejo la tarea en estado seguro; puedo retomarla, informar del "
        "estado o esperar aqui."
    ),
    CommandAction.ARM_READY: (
        "Brazo D1 desplegado y listo para manipular. Puedo coger la botella, "
        "pulsar el boton o, al terminar, replegarlo."
    ),
    CommandAction.ARM_STOW: (
        "Brazo D1 replegado y asegurado. Listo para navegar o empezar otra tarea."
    ),
    CommandAction.GRIPPER_OPEN: (
        "Pinza abierta. Puedo acercarme a un objeto y cogerlo, o cerrarla cuando "
        "quieras."
    ),
    CommandAction.GRIPPER_CLOSE: (
        "Pinza cerrada con firmeza suave. Mantengo lo que sujete; la abro para "
        "soltarlo."
    ),
    CommandAction.INSPECT: (
        "Inspeccion sin contacto realizada. Puedo sacar una foto, acercarme mas o "
        "pasar a otra tarea."
    ),
    CommandAction.INSPECT_MARKER: (
        "Marcador inspeccionado y leido. Puedo fotografiarlo, acercarme o seguir a "
        "otro objetivo."
    ),
    CommandAction.PICK_MARKER_OBJECT: (
        "Objeto del marcador recogido con el brazo. Puedo transportarlo, soltarlo o "
        "inspeccionarlo."
    ),
    CommandAction.PUSH_OBJECT: (
        "Preparo un empuje suave y acotado sobre el objeto validado. La accion "
        "queda registrada como mock de contacto en simulacion."
    ),
    CommandAction.GRASP_OBJECT: (
        "Preparo el agarre suave con el brazo D1 sobre el objeto validado."
    ),
    CommandAction.PRESS_BUTTON: (
        "Preparo un unico pulsado suave sobre el boton de demostracion autorizado."
    ),
    CommandAction.TAKE_SNAPSHOT: (
        "Foto tomada y guardada sin moverme. Si quieres, inspecciono la zona, me "
        "acerco a un objeto o repito la captura."
    ),
    CommandAction.STATUS: (
        "Te paso mi estado y lo que puedo hacer ahora mismo. Dime la siguiente "
        "tarea cuando quieras."
    ),
    CommandAction.REPORT_STATUS: (
        "Te paso mi estado y lo que puedo hacer ahora mismo. Dime la siguiente "
        "tarea cuando quieras."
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
                "Orden validada y enviada al bridge fisico. El movimiento aun no "
                "se considera completado; confirma su estado en la telemetria ROS."
            )
        canonical = EXECUTED_ACTION_MESSAGES.get(command.action)
        if canonical is None:
            return (
                f"Hecho. He completado {command.action.value} sobre "
                f"{command.target.value}. Dime la siguiente tarea cuando quieras."
            )
        # Variacion natural: a veces la frase concreta de la accion, a veces una
        # generica del mismo estilo (clave estable = texto de la orden). Las
        # acciones largas conservan el estilo "Orden recibida" (sin anunciar fin).
        return phrasebook.execution_confirmation(
            command.action.value,
            key=command.normalized_text or command.action.value,
            canonical=canonical,
        )

    return "Comando aceptado sin detalles extra de ejecucion."
