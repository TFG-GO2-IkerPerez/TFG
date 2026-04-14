from __future__ import annotations

import json

from intent_parser import HighLevelCommand

from .manager import CommandOutcome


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
        return f"Ejecutado {command.action.value} sobre {command.target.value}."

    return "Comando aceptado sin detalles extra de ejecucion."
