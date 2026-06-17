from __future__ import annotations

import json

from intent_parser import CommandAction, HighLevelCommand

from .manager import CommandOutcome

# Confirmacion rica por accion ejecutada: en vez de "Ejecutado X sobre Y" (sosa y
# repetida), el robot nombra la tarea hecha y sugiere proximos pasos coherentes.
# Es la frase que el gateway habla y muestra para acciones inmediatas (no las
# long-running, que confirman su final por el stream de eventos del runtime).
EXECUTED_ACTION_MESSAGES: dict[CommandAction, str] = {
    CommandAction.MOVE_FORWARD: (
        "Hecho: he avanzado en linea recta. Puedo seguir avanzando, girar o "
        "quedarme donde estoy."
    ),
    CommandAction.MOVE_BACKWARD: (
        "Hecho: he retrocedido con cuidado. Dime si quieres que gire, avance o "
        "me detenga."
    ),
    CommandAction.TURN_LEFT: (
        "Listo: he girado a la izquierda. Puedo seguir orientandome, avanzar o parar."
    ),
    CommandAction.TURN_RIGHT: (
        "Listo: he girado a la derecha. Puedo seguir orientandome, avanzar o parar."
    ),
    CommandAction.GO_TO_POSE: (
        "He llegado al punto indicado. Desde aqui puedo inspeccionar, sacar una "
        "foto o ir a otro destino."
    ),
    CommandAction.RETURN_HOME: (
        "Estoy de vuelta en la zona segura. Tarea lista; puedo esperar aqui o "
        "empezar otra ruta."
    ),
    CommandAction.APPROACH_MARKER: (
        "Me he acercado al marcador. Puedo inspeccionarlo, fotografiarlo o seguir "
        "a otro objetivo."
    ),
    CommandAction.FIND_VISUAL_TARGET: (
        "Objetivo visual localizado y encarado. Puedo acercarme mas, sacarle una "
        "foto o inspeccionarlo."
    ),
    CommandAction.PATROL_ROUTE: (
        "Ruta de patrulla completada. Puedo repetirla, volver a la zona segura o "
        "cambiar de tarea."
    ),
    CommandAction.PATROL_HAZARDOUS_ZONES: (
        "Patrulla de zonas peligrosas terminada sin incidencias. Puedo repetir la "
        "ronda o informar del estado."
    ),
    CommandAction.EXPLORE_ENVIRONMENT: (
        "Exploracion del entorno completada. Puedo volver a la zona segura, "
        "patrullar o detallar lo que he visto."
    ),
    CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE: (
        "Abortado a zona segura por una ruta despejada. El robot esta a salvo y "
        "a la espera de nuevas ordenes."
    ),
    CommandAction.INSPECT_HAZARD_ZONE: (
        "Inspeccion de la zona de riesgo registrada. Puedo sacar mas fotos, volver "
        "a la zona segura o continuar."
    ),
    CommandAction.GO_TO_CHARGING_STATION: (
        "He llegado a la estacion de carga. Puedo quedarme cargando o reanudar "
        "tareas cuando quieras."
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
        return EXECUTED_ACTION_MESSAGES.get(
            command.action,
            f"Hecho. He completado {command.action.value} sobre "
            f"{command.target.value}. Dime la siguiente tarea cuando quieras.",
        )

    return "Comando aceptado sin detalles extra de ejecucion."
