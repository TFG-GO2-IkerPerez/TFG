"""Adaptador uSLAM del Go2 (mapping/localizacion/navegacion) para la fase de
laboratorio (P2). Logica pura, validable offline.

El uslam_server del Go2 se controla por `rt/uslam/client_command` con strings
`module/action[/args]` (a diferencia de Sport Mode, NO usa api_id). El riesgo
obvio es construir strings libres; aqui SOLO se permiten pares (module, action)
de un CATALOGO CERRADO y los argumentos se sanean (sin barras/espacios/inyeccion).

Como el runtime real: por defecto NO publica (transporte audit_log); construye un
descriptor de comando validado. El unico camino al robot sigue siendo el bridge
supervisado, nunca este adaptador directamente.

Credito (idea/documentacion reimplementada, sin copiar codigo): legion1581/unitree_ui
(MIT, docs de uslam_server).
"""

from __future__ import annotations

import re
from enum import Enum

# Catalogo CERRADO de comandos uSLAM. module -> action -> requiere_arg.
_USLAM_CATALOG: dict[str, dict[str, bool]] = {
    "mapping": {"start": False, "stop": False, "save": True},
    "localization": {"start": False, "stop": False, "relocalize": False},
    "navigation": {"start": True, "cancel": False, "pause": False, "resume": False},
}

# Argumentos seguros: solo alfanumerico, guion y guion bajo (sin / ni espacios).
_SAFE_ARG = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class NavigationState(str, Enum):
    """Estados de navegacion uSLAM, mapeados a un enum cerrado."""

    IDLE = "idle"
    LOCALIZING = "localizing"
    MAPPING = "mapping"
    NAVIGATING = "navigating"
    REACHED = "reached"
    NO_PATH = "no_path"
    TIMEOUT = "timeout"
    GOAL_OCCUPIED = "goal_occupied"
    ABORTED = "aborted"
    UNKNOWN = "unknown"


_RAW_STATE_MAP = {
    "idle": NavigationState.IDLE,
    "localizing": NavigationState.LOCALIZING,
    "mapping": NavigationState.MAPPING,
    "navigating": NavigationState.NAVIGATING,
    "running": NavigationState.NAVIGATING,
    "reached": NavigationState.REACHED,
    "arrived": NavigationState.REACHED,
    "success": NavigationState.REACHED,
    "no_path": NavigationState.NO_PATH,
    "nopath": NavigationState.NO_PATH,
    "unreachable": NavigationState.NO_PATH,
    "timeout": NavigationState.TIMEOUT,
    "goal_occupied": NavigationState.GOAL_OCCUPIED,
    "occupied": NavigationState.GOAL_OCCUPIED,
    "aborted": NavigationState.ABORTED,
    "canceled": NavigationState.ABORTED,
    "cancelled": NavigationState.ABORTED,
}

USLAM_COMMAND_TOPIC = "rt/uslam/client_command"


class Go2SlamAdapter:
    def __init__(self) -> None:
        self._state = NavigationState.IDLE

    @property
    def state(self) -> NavigationState:
        return self._state

    def build_command(
        self, module: str, action: str, arg: str | None = None
    ) -> dict[str, object]:
        """Construye un descriptor de comando uSLAM validado contra el catalogo.

        Lanza ValueError si el par (module, action) no esta en el catalogo
        cerrado, si falta un arg requerido, o si el arg no es seguro. NUNCA
        construye un string libre.
        """
        module_n = str(module).strip().lower()
        action_n = str(action).strip().lower()
        if module_n not in _USLAM_CATALOG:
            raise ValueError(f"Modulo uSLAM no permitido: {module!r}")
        if action_n not in _USLAM_CATALOG[module_n]:
            raise ValueError(f"Accion uSLAM no permitida: {module_n}/{action!r}")

        requires_arg = _USLAM_CATALOG[module_n][action_n]
        if requires_arg:
            if arg is None:
                raise ValueError(f"{module_n}/{action_n} requiere un argumento.")
            if not _SAFE_ARG.match(str(arg)):
                raise ValueError(
                    f"Argumento uSLAM inseguro {arg!r}: solo [A-Za-z0-9_-], 1-64."
                )
            command_string = f"{module_n}/{action_n}/{arg}"
        else:
            if arg is not None:
                raise ValueError(f"{module_n}/{action_n} no acepta argumento.")
            command_string = f"{module_n}/{action_n}"

        return {
            "schema": "tfg.go2.uslam_command.v1",
            "topic": USLAM_COMMAND_TOPIC,
            "module": module_n,
            "action": action_n,
            "arg": arg,
            "command_string": command_string,
            "command_kind": "uslam_string",
            "transport": "audit_log",
            "published": False,
            "note": "Solo el bridge supervisado publica a uSLAM; este adaptador no.",
        }

    # Atajos de alto nivel (todos pasan por build_command, enum cerrado).
    def start_mapping(self) -> dict[str, object]:
        self._state = NavigationState.MAPPING
        return self.build_command("mapping", "start")

    def stop_mapping(self) -> dict[str, object]:
        self._state = NavigationState.IDLE
        return self.build_command("mapping", "stop")

    def save_map(self, map_name: str) -> dict[str, object]:
        return self.build_command("mapping", "save", map_name)

    def start_localization(self) -> dict[str, object]:
        self._state = NavigationState.LOCALIZING
        return self.build_command("localization", "start")

    def navigate_to(self, goal_label: str) -> dict[str, object]:
        descriptor = self.build_command("navigation", "start", goal_label)
        self._state = NavigationState.NAVIGATING
        return descriptor

    def cancel(self) -> dict[str, object]:
        descriptor = self.build_command("navigation", "cancel")
        self._state = NavigationState.ABORTED
        return descriptor

    @staticmethod
    def interpret_state(raw: str) -> NavigationState:
        return _RAW_STATE_MAP.get(str(raw).strip().lower(), NavigationState.UNKNOWN)

    def apply_state(self, raw: str) -> NavigationState:
        self._state = self.interpret_state(raw)
        return self._state
