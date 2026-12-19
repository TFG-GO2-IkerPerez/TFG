"""Catalogo y grafo de interaccion guiado para el Centro de Control.

FUENTE DE VERDAD del grafo de acciones de la UI. El grafo es ademas un CONTROLADOR:
sus botones mandan ordenes reales (no solo guia). Es COMPLETO y POR ESCENARIO: cada
mapa de simulacion expone exactamente sus zonas/objetos/marcadores reales, espejo de
``mock_hw.sim_catalog`` (anti-drift verificado en tests/test_action_context.py, que
importa la fuente real). Los comandos coinciden con lo que entiende el parser cerrado
y resuelven a coordenadas reales.

Expone:
* ``ACTION_GROUPS``: catalogo plano COMPLETO (command/label/kind), unica sede de comandos.
* ``availability()``: regla dual-mode (SIMULACION / HARDWARE_*) recibiendo la politica.
* ``SCENARIO_ENTITIES``: que zonas/objetos/marcas tiene cada mapa (espejo de SCENARIOS).
* ``build_interaction_graph(mode, scenario)``: grafo de "momentos" del robot, filtrado y
  podado a las entidades reales del escenario activo; ramas con conteo; continuaciones.
"""

from __future__ import annotations

from typing import Any

# kind -> clasificacion para decidir disponibilidad por modo:
#   query      lectura/estado, sin movimiento            -> siempre permitido
#   stop       parada/aborto de seguridad                -> siempre permitido
#   perception camara/foto, sin movimiento               -> siempre permitido
#   move       desplazamiento corto (avanza/gira)        -> hardware con movimiento
#   nav        navegacion Nav2 a pose/objeto/marca        -> hardware con mapa validado
#   arm        brazo/pinza D1 (manipulador)              -> hardware con movimiento
#   task       tarea autonoma larga (patrulla/explora)   -> hardware con mapa validado
#   interaction contacto objeto-base de lazo cerrado     -> solo hardware full validado

# --------------------------------------------------------------------------- #
# Entidades reales (claves == mock_hw.sim_catalog). command = frase canonica que
# el parser resuelve a las coordenadas reales. label = etiqueta corta para la card.
# --------------------------------------------------------------------------- #

STATION_COMMANDS: dict[str, str] = {
    "inspection_station": "robot, ve a la zona de inspeccion",
    "pickup_station": "robot, ve al punto de recogida",
    "charging_station": "robot, ve a la estacion de carga",
    "safe_zone": "robot, ve a la zona segura",
    "hazard_dump": "robot, ve a la zona de vertido",
    "obstacle_labyrinth": "robot, ve al laberinto",
    "checkpoint_32": "robot, ve al punto 32",
    "yellow_target": "robot, ve al objetivo amarillo",
}
STATION_LABELS: dict[str, str] = {
    "inspection_station": "Zona inspeccion",
    "pickup_station": "Recogida A1",
    "charging_station": "Estacion de carga",
    "safe_zone": "Zona segura",
    "hazard_dump": "Zona de vertido",
    "obstacle_labyrinth": "Laberinto",
    "checkpoint_32": "Punto 32",
    "yellow_target": "Objetivo amarillo",
}
# Estaciones operativas vs de transito/base (para partir el menu de zonas).
_WORK_STATIONS = (
    "inspection_station",
    "pickup_station",
    "charging_station",
    "hazard_dump",
    "yellow_target",
)
_TRANSIT_STATIONS = ("safe_zone", "obstacle_labyrinth", "checkpoint_32")

OBJECT_COMMANDS: dict[str, str] = {
    "ball_orange": "robot, acercate a la pelota naranja",
    "bottle_green": "robot, ve a la botella verde",
    "box_blue": "robot, inspecciona la caja azul",
    "button_red": "robot, acercate al boton rojo",
}
OBJECT_LABELS: dict[str, str] = {
    "ball_orange": "Pelota naranja",
    "bottle_green": "Botella verde",
    "box_blue": "Caja azul",
    "button_red": "Boton rojo",
}

# Marcador ArUco -> estacion que lo porta (solo los que tienen goal navegable).
STATION_MARKER: dict[str, str] = {
    "inspection_station": "23",
    "pickup_station": "1",
    "hazard_dump": "5",
    "checkpoint_32": "32",
    "yellow_target": "40",
}
MARKER_LABELS: dict[str, str] = {
    "23": "Marca 23 inspeccion",
    "1": "Marca 1 recogida",
    "5": "Marca 5 vertido",
    "32": "Marca 32 checkpoint",
    "40": "Marca 40 visual",
}

HOME_COMMAND = "robot, vuelve a casa"

# Acciones universales (presentes en cualquier mapa): no se filtran por escenario.
_MOVE_ACTIONS = [
    ("robot, avanza medio metro", "Avanzar 0.5 m", "move"),
    ("robot, retrocede 20 centimetros", "Retroceder 20 cm", "move"),
    ("robot, gira 90 grados a la izquierda", "Girar izquierda", "move"),
    ("robot, gira 90 grados a la derecha", "Girar derecha", "move"),
]
_ARM_ACTIONS = [
    ("robot, sube el brazo", "Subir brazo", "arm"),
    ("robot, abre la pinza", "Abrir pinza", "arm"),
    ("robot, cierra la pinza", "Cerrar pinza", "arm"),
    ("robot, recoge el brazo", "Recoger brazo", "arm"),
    ("robot, saca una foto", "Sacar foto", "perception"),
]
_OBJECT_INTERACTIONS = [
    (
        "robot, empuja la pelota naranja",
        "Empujar pelota",
        "interaction",
        "ball_orange",
    ),
    ("robot, coge la botella verde", "Sujetar botella", "arm", "bottle_green"),
    ("robot, pulsa el boton rojo", "Pulsar boton", "arm", "button_red"),
]
_TASK_ACTIONS = [
    ("robot, patrulla las zonas peligrosas", "Patrulla peligros", "task"),
    ("robot, explora el laboratorio", "Explorar", "task"),
    ("inicia la ruta guiada de objetos", "Ruta guiada objetos", "task"),
    ("haz la demo guiada de capacidades", "Ruta guiada completa", "task"),
]
GUIDED_COMMANDS = {
    "inicia la ruta guiada de objetos",
    "haz la demo guiada de capacidades",
}


# Acciones de marcador (approach por marca + inspect 32 + pick 1).
def _marker_action(marker_id: str, verb: str) -> tuple[str, str, str, str]:
    if verb == "approach":
        return (
            f"robot, acercate al marcador {marker_id}",
            MARKER_LABELS[marker_id],
            "nav",
            marker_id,
        )
    if verb == "inspect":
        return (
            f"robot, inspecciona el marcador {marker_id}",
            f"Inspeccionar marca {marker_id}",
            "nav",
            marker_id,
        )
    return (
        f"robot, recoge la muestra del marcador {marker_id}",
        f"Recoger muestra {marker_id}",
        "task",
        marker_id,
    )


# (command, label, kind, marker_id) de cada accion de marcador del catalogo.
_MARKER_ACTIONS = [
    _marker_action("23", "approach"),
    _marker_action("1", "approach"),
    _marker_action("32", "inspect"),
    _marker_action("5", "approach"),
    _marker_action("40", "approach"),
    _marker_action("1", "pick"),
]

# --------------------------------------------------------------------------- #
# Catalogo plano COMPLETO (ACTION_GROUPS) derivado de las entidades + universales.
# --------------------------------------------------------------------------- #


def _zone_actions() -> list[dict[str, Any]]:
    actions = [
        {"command": STATION_COMMANDS[key], "label": STATION_LABELS[key], "kind": "nav"}
        for key in STATION_COMMANDS
    ]
    actions.append({"command": HOME_COMMAND, "label": "Volver a casa", "kind": "nav"})
    return actions


ACTION_GROUPS: list[dict[str, Any]] = [
    {"key": "zonas", "title": "Zonas", "actions": _zone_actions()},
    {
        "key": "objetos",
        "title": "Objetos",
        "actions": [
            {
                "command": OBJECT_COMMANDS[key],
                "label": OBJECT_LABELS[key],
                "kind": "nav",
            }
            for key in OBJECT_COMMANDS
        ],
    },
    {
        "key": "marcas",
        "title": "Marcas ArUco",
        "actions": [
            {"command": command, "label": label, "kind": kind}
            for command, label, kind, _marker in _MARKER_ACTIONS
        ],
    },
    {
        "key": "movimiento",
        "title": "Movimiento",
        "actions": [
            {"command": command, "label": label, "kind": kind}
            for command, label, kind in _MOVE_ACTIONS
        ],
    },
    {
        "key": "brazo",
        "title": "Brazo y vision",
        "actions": [
            {"command": command, "label": label, "kind": kind}
            for command, label, kind in _ARM_ACTIONS
        ]
        + [
            {"command": command, "label": label, "kind": kind}
            for command, label, kind, _object in _OBJECT_INTERACTIONS
        ],
    },
    {
        "key": "tareas",
        "title": "Tareas y seguridad",
        "actions": [
            {"command": command, "label": label, "kind": kind}
            for command, label, kind in _TASK_ACTIONS
        ]
        + [
            {"command": "robot, estado", "label": "Estado", "kind": "query"},
            {"command": "robot para", "label": "PARAR", "kind": "stop"},
            {
                "command": "robot, aborta a zona segura",
                "label": "Abortar a zona segura",
                "kind": "stop",
            },
        ],
    },
]

_ALWAYS_ALLOWED = {"query", "stop", "perception"}

_ACTION_BY_COMMAND: dict[str, dict[str, Any]] = {
    action["command"]: action for group in ACTION_GROUPS for action in group["actions"]
}

# Comandos "scoped" por escenario (zonas + objetos + marcadores). Lo demas es universal.
ENTITY_COMMANDS: set[str] = (
    set(STATION_COMMANDS.values())
    | set(OBJECT_COMMANDS.values())
    | {command for command, _l, _k, _m in _MARKER_ACTIONS}
    | {command for command, _l, _k, _o in _OBJECT_INTERACTIONS}
    | GUIDED_COMMANDS
)
_MARKER_OF_COMMAND: dict[str, str] = {
    command: marker for command, _l, _k, marker in _MARKER_ACTIONS
}

SAFETY_COMMANDS = [
    "robot, estado",
    "robot para",
    "robot, aborta a zona segura",
]

# --------------------------------------------------------------------------- #
# Escenarios (espejo de mock_hw.sim_catalog.SCENARIOS; verificado por test).
# --------------------------------------------------------------------------- #

_ALL_STATIONS = list(STATION_COMMANDS)
_ALL_OBJECTS = list(OBJECT_COMMANDS)

SCENARIO_ENTITIES: dict[str, dict[str, list[str]]] = {
    "lab_basic": {
        "stations": ["safe_zone", "inspection_station", "checkpoint_32"],
        "objects": ["ball_orange", "bottle_green"],
    },
    "lab_semantic": {"stations": _ALL_STATIONS, "objects": _ALL_OBJECTS},
    "lab_obstacles": {
        "stations": ["safe_zone", "obstacle_labyrinth", "checkpoint_32"],
        "objects": ["box_blue"],
    },
    "lab_interaction": {
        "stations": [
            "safe_zone",
            "inspection_station",
            "pickup_station",
            "yellow_target",
        ],
        "objects": _ALL_OBJECTS,
    },
    "lab_discovery": {
        "stations": ["safe_zone", "checkpoint_32", "yellow_target"],
        "objects": _ALL_OBJECTS,
    },
    "lab_office": {
        "stations": [
            "safe_zone",
            "inspection_station",
            "pickup_station",
            "charging_station",
            "hazard_dump",
            "obstacle_labyrinth",
            "checkpoint_32",
            "yellow_target",
        ],
        "objects": _ALL_OBJECTS,
    },
    "lab_stress": {
        "stations": ["safe_zone", "obstacle_labyrinth", "checkpoint_32"],
        "objects": ["box_blue"],
    },
}
DEFAULT_SCENARIO = "lab_semantic"


def _scenario_entity_commands(scenario: str) -> set[str]:
    """Comandos de zona/objeto/marca disponibles en un escenario (resto = universal)."""
    spec = SCENARIO_ENTITIES.get(scenario, SCENARIO_ENTITIES[DEFAULT_SCENARIO])
    commands: set[str] = set()
    for key in spec["stations"]:
        commands.add(STATION_COMMANDS[key])
        marker = STATION_MARKER.get(key)
        if marker:
            for command, _l, _k, mk in _MARKER_ACTIONS:
                if mk == marker:
                    commands.add(command)
    for key in spec["objects"]:
        commands.add(OBJECT_COMMANDS[key])
        for command, _label, _kind, object_key in _OBJECT_INTERACTIONS:
            if object_key == key:
                commands.add(command)
    if scenario in {"lab_semantic", "lab_office", "lab_stress"}:
        commands.update(GUIDED_COMMANDS)
    return commands


def availability(
    kind: str, target_mode: str, *, policy: dict[str, Any] | None = None
) -> tuple[bool, bool, str]:
    """Devuelve (allowed, requires_confirm, reason) para una accion en un modo.

    query/stop/perception siempre; SIMULATION todo libre; IDLE/sin politica bloqueado;
    HARDWARE segun movement (blocked/micro/mapped/full) y requires_presence.
    """
    mode = (target_mode or "IDLE").upper()
    if kind in _ALWAYS_ALLOWED:
        return True, False, ""
    if mode == "SIMULATION":
        return True, False, ""
    if mode == "IDLE" or policy is None:
        return False, False, "Inicia simulacion o un modo hardware"
    movement = str(policy.get("movement", "blocked"))
    confirm = bool(policy.get("requires_presence"))
    if movement == "blocked":
        return False, False, "Modo seguro: no se publica movimiento real"
    if kind in {"arm", "move"}:
        return True, confirm, ""
    if kind == "interaction":
        if movement == "full":
            return True, confirm, ""
        return False, False, "Requiere control de contacto real validado"
    if kind in {"nav", "task"}:
        if movement in {"mapped", "full"}:
            return True, confirm, ""
        return False, False, "Requiere un modo con mapa validado"
    return False, False, ""


# --------------------------------------------------------------------------- #
# Grafo de interaccion (nodos estaticos; las zonas/objetos/marcas se filtran y podan
# por escenario en build_interaction_graph). Opcion: rama {"to","label"} o accion
# {"command","next"?,"recommended"?}.
# --------------------------------------------------------------------------- #


def _zone_option(key: str, recommended: bool = False) -> dict[str, Any]:
    return {
        "command": STATION_COMMANDS[key],
        "next": "en_zona",
        "recommended": recommended,
    }


def _marker_option(command: str, recommended: bool = False) -> dict[str, Any]:
    return {"command": command, "next": "cerca_marca", "recommended": recommended}


INTERACTION_NODES: list[dict[str, Any]] = [
    {
        "id": "inicio",
        "label": "Inicio",
        "hint": "Elige que hacer o dilo por voz. El robot te guia paso a paso.",
        "parent": None,
        "options": [
            {"to": "zonas", "label": "Ir a una zona", "recommended": True},
            {
                "to": "objetos",
                "label": "Interactuar con un objeto",
                "recommended": True,
            },
            {"to": "marcas", "label": "Marcas ArUco"},
            {"to": "movimiento", "label": "Mover manualmente"},
            {"to": "brazo", "label": "Brazo y vision"},
            {"to": "tareas", "label": "Tareas autonomas"},
        ],
    },
    {
        "id": "zonas",
        "label": "Ir a una zona",
        "hint": "Zonas de trabajo o puntos de transito. Elige un grupo.",
        "parent": "inicio",
        "options": [
            {"to": "zonas_trabajo", "label": "Zonas de trabajo", "recommended": True},
            {"to": "zonas_transito", "label": "Transito y vuelta"},
        ],
    },
    {
        "id": "zonas_trabajo",
        "label": "Zonas de trabajo",
        "hint": "Destinos operativos. El robot navega y avisa al llegar.",
        "parent": "zonas",
        "options": [
            _zone_option(key, recommended=(key == "inspection_station"))
            for key in _WORK_STATIONS
        ],
    },
    {
        "id": "zonas_transito",
        "label": "Transito y vuelta",
        "hint": "Puntos de paso y regreso a la base.",
        "parent": "zonas",
        "options": [_zone_option(key) for key in _TRANSIT_STATIONS]
        + [{"command": HOME_COMMAND, "next": "inicio"}],
    },
    {
        "id": "en_zona",
        "label": "En la zona",
        "hint": "Has llegado. Inspecciona, saca foto o ve a otro sitio.",
        "parent": "zonas",
        "options": [
            {"command": "robot, saca una foto", "recommended": True},
            {"to": "objetos", "label": "Buscar un objeto aqui"},
            {"to": "marcas", "label": "Inspeccionar una marca"},
            {"to": "zonas", "label": "Ir a otra zona"},
            {"command": "robot, estado"},
        ],
    },
    {
        "id": "objetos",
        "label": "Interactuar con un objeto",
        "hint": "Elige el objeto al que acercarse.",
        "parent": "inicio",
        "options": [
            {
                "command": OBJECT_COMMANDS[key],
                "next": "cerca_objeto",
                "recommended": (key == "ball_orange"),
            }
            for key in OBJECT_COMMANDS
        ],
    },
    {
        "id": "cerca_objeto",
        "label": "Junto al objeto",
        "hint": "Estas junto al objeto. Observa o usa el brazo.",
        "parent": "objetos",
        "options": [
            {"command": "robot, saca una foto", "recommended": True},
            *[
                {"command": command}
                for command, _label, _kind, _object_key in _OBJECT_INTERACTIONS
            ],
            {"to": "brazo", "label": "Usar el brazo"},
            {"to": "objetos", "label": "Ir a otro objeto"},
            {"command": "robot, estado"},
        ],
    },
    {
        "id": "marcas",
        "label": "Marcas ArUco",
        "hint": "Acercate a una marca o inspecciona/recoge su muestra.",
        "parent": "inicio",
        "options": [
            _marker_option(command, recommended=(marker == "23"))
            for command, _l, _k, marker in _MARKER_ACTIONS
        ],
    },
    {
        "id": "cerca_marca",
        "label": "En la marca",
        "hint": "Documenta la marca o recoge la muestra con el brazo.",
        "parent": "marcas",
        "options": [
            {"command": "robot, saca una foto", "recommended": True},
            {"to": "brazo", "label": "Usar el brazo"},
            {"command": "robot, estado"},
        ],
    },
    {
        "id": "movimiento",
        "label": "Mover manualmente",
        "hint": "Pasos cortos y giros. Util para ajustar la posicion.",
        "parent": "inicio",
        "options": [
            {"command": command, "recommended": (command == _MOVE_ACTIONS[0][0])}
            for command, _l, _k in _MOVE_ACTIONS
        ],
    },
    {
        "id": "brazo",
        "label": "Brazo y vision",
        "hint": "Prepara el brazo, abre/cierra la pinza o saca una foto.",
        "parent": "inicio",
        "options": [
            {"command": command, "recommended": (command == _ARM_ACTIONS[0][0])}
            for command, _l, _k in _ARM_ACTIONS
        ],
    },
    {
        "id": "tareas",
        "label": "Tareas autonomas",
        "hint": "Lanza una mision autonoma. Podras seguir su estado o pararla.",
        "parent": "inicio",
        "options": [
            {
                "command": "robot, patrulla las zonas peligrosas",
                "next": "en_tarea",
                "recommended": True,
            },
            {"command": "robot, explora el laboratorio", "next": "en_tarea"},
            {
                "command": "inicia la ruta guiada de objetos",
                "next": "en_tarea",
            },
            {
                "command": "haz la demo guiada de capacidades",
                "next": "en_tarea",
            },
        ],
    },
    {
        "id": "en_tarea",
        "label": "Tarea en curso",
        "hint": "Mision autonoma en marcha. Consulta estado o detenla.",
        "parent": "tareas",
        "options": [
            {"command": "robot, estado", "recommended": True},
            {"command": "robot para", "next": "detenido"},
            {"to": "inicio", "label": "Volver al inicio"},
        ],
    },
    {
        "id": "detenido",
        "label": "Robot detenido",
        "hint": "Parada aplicada. Revisa el estado y reanuda con cuidado.",
        "parent": "inicio",
        "options": [
            {"command": "robot, estado", "recommended": True},
            {"command": HOME_COMMAND},
            {"to": "inicio", "label": "Volver al inicio"},
        ],
    },
]

START_NODE = "inicio"

# Mapa accion-de-runtime -> nodo de continuacion (telemetria phase=completed abre el
# contexto siguiente). Claves = valores de intent_parser.CommandAction (anti-drift).
ACTION_TO_CONTINUATION: dict[str, str] = {
    "go_to_pose": "en_zona",
    "go_to_charging_station": "en_zona",
    "inspect_hazard_zone": "en_zona",
    "return_home": "inicio",
    "find_visual_target": "cerca_objeto",
    "approach_marker": "cerca_marca",
    "inspect_marker": "cerca_marca",
    "pick_marker_object": "cerca_marca",
    "arm_ready": "brazo",
    "arm_stow": "brazo",
    "gripper_open": "brazo",
    "gripper_close": "brazo",
    "move_forward": "movimiento",
    "move_backward": "movimiento",
    "turn_left": "movimiento",
    "turn_right": "movimiento",
    "patrol_route": "en_tarea",
    "patrol_hazardous_zones": "en_tarea",
    "explore_environment": "en_tarea",
    "guided_demo_route": "en_tarea",
    "continue_guided_route": "en_tarea",
    "push_object": "cerca_objeto",
    "grasp_object": "cerca_objeto",
    "press_button": "cerca_objeto",
    "emergency_abort_to_safe_zone": "detenido",
    "stop": "detenido",
}


def _annotate_action(
    command: str,
    *,
    mode: str,
    policy: dict[str, Any] | None,
    recommended: bool,
    next_node: str | None,
) -> dict[str, Any]:
    meta = _ACTION_BY_COMMAND[command]
    allowed, confirm, reason = availability(meta["kind"], mode, policy=policy)
    return {
        "type": "action",
        "command": command,
        "label": meta["label"],
        "kind": meta["kind"],
        "allowed": allowed,
        "requires_confirm": confirm,
        "reason": reason,
        "recommended": recommended,
        "next_node": next_node,
    }


def _reachable_actions(
    node_id: str, nodes_by_id: dict[str, dict[str, Any]], _seen: set[str] | None = None
) -> list[str]:
    """Comandos de accion alcanzables desde un nodo siguiendo ramas (sin ciclos)."""
    seen = set() if _seen is None else _seen
    if node_id in seen:
        return []
    seen.add(node_id)
    node = nodes_by_id.get(node_id)
    if not node:
        return []
    commands: list[str] = []
    for option in node["options"]:
        if "to" in option:
            commands.extend(_reachable_actions(option["to"], nodes_by_id, seen))
        elif option.get("command"):
            commands.append(option["command"])
    return commands


def _reachable_node_ids(start: str, nodes_by_id: dict[str, dict[str, Any]]) -> set[str]:
    """Nodos alcanzables desde start via ramas (to) Y continuaciones (next)."""
    reachable = {start}
    frontier = [start]
    while frontier:
        current = frontier.pop()
        node = nodes_by_id.get(current)
        if not node:
            continue
        for option in node["options"]:
            target = option.get("to") or option.get("next")
            if target and target in nodes_by_id and target not in reachable:
                reachable.add(target)
                frontier.append(target)
    return reachable


def _build_node(
    node: dict[str, Any],
    mode: str,
    policy: dict[str, Any] | None,
    nodes_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    options: list[dict[str, Any]] = []
    for option in node["options"]:
        if "to" in option:
            target = option["to"]
            reachable = _reachable_actions(target, nodes_by_id)
            allowed = any(
                availability(_ACTION_BY_COMMAND[cmd]["kind"], mode, policy=policy)[0]
                for cmd in reachable
            )
            options.append(
                {
                    "type": "branch",
                    "to": target,
                    "label": option["label"],
                    "recommended": bool(option.get("recommended")),
                    "allowed": allowed,
                    "count": len(reachable),
                }
            )
        else:
            options.append(
                _annotate_action(
                    option["command"],
                    mode=mode,
                    policy=policy,
                    recommended=bool(option.get("recommended")),
                    next_node=option.get("next"),
                )
            )
    return {
        "id": node["id"],
        "label": node["label"],
        "hint": node["hint"],
        "parent": node["parent"],
        "options": options,
    }


def _scenario_node_defs(scenario: str) -> dict[str, dict[str, Any]]:
    """Copia de INTERACTION_NODES filtrada (acciones de entidades fuera del mapa) y
    podada (ramas vacias + nodos inalcanzables)."""
    keep = _scenario_entity_commands(scenario)

    def keep_action(command: str) -> bool:
        return command not in ENTITY_COMMANDS or command in keep

    raw: dict[str, dict[str, Any]] = {}
    for node in INTERACTION_NODES:
        options = []
        for option in node["options"]:
            if "to" in option:
                options.append(dict(option))
            elif keep_action(option["command"]):
                options.append(dict(option))
        raw[node["id"]] = {
            "id": node["id"],
            "label": node["label"],
            "hint": node["hint"],
            "parent": node["parent"],
            "options": options,
        }

    changed = True
    while changed:
        changed = False
        for node in raw.values():
            pruned = []
            for option in node["options"]:
                if "to" in option and not _reachable_actions(option["to"], raw):
                    changed = True
                    continue
                pruned.append(option)
            if len(pruned) != len(node["options"]):
                node["options"] = pruned
        reachable = _reachable_node_ids(START_NODE, raw)
        for node_id in [n for n in raw if n != START_NODE and n not in reachable]:
            del raw[node_id]
            changed = True
    return raw


def build_interaction_graph(
    target_mode: str,
    *,
    scenario: str = DEFAULT_SCENARIO,
    real_mode_policies: dict[str, Any] | None = None,
    sim_permissive: bool = False,
) -> dict[str, Any]:
    """Grafo de interaccion anotado para el modo activo y el escenario (mapa)."""
    mode = (target_mode or "IDLE").upper()
    policy = (real_mode_policies or {}).get(mode)
    scen = scenario if scenario in SCENARIO_ENTITIES else DEFAULT_SCENARIO
    raw = _scenario_node_defs(scen)
    nodes = {
        node_id: _build_node(node, mode, policy, raw) for node_id, node in raw.items()
    }
    safety = [
        _annotate_action(
            command, mode=mode, policy=policy, recommended=False, next_node=None
        )
        for command in SAFETY_COMMANDS
    ]
    return {
        "start": START_NODE,
        "scenario": scen,
        "emergency_node": "detenido" if "detenido" in nodes else START_NODE,
        "continuations": dict(ACTION_TO_CONTINUATION),
        "nodes": nodes,
        "safety": safety,
    }


def build_action_context(
    target_mode: str,
    *,
    scenario: str = DEFAULT_SCENARIO,
    real_mode_policies: dict[str, Any] | None = None,
    sim_permissive: bool = False,
    perception_inventory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Contexto para la UI: grafo guiado (por escenario) + catalogo plano completo."""
    mode = (target_mode or "IDLE").upper()
    policy = (real_mode_policies or {}).get(mode)
    graph = build_interaction_graph(
        mode,
        scenario=scenario,
        real_mode_policies=real_mode_policies,
        sim_permissive=sim_permissive,
    )
    _apply_discovery_inventory(
        graph,
        mode=mode,
        policy=policy,
        inventory=perception_inventory or {},
    )
    groups: list[dict[str, Any]] = []
    for group in ACTION_GROUPS:
        actions = []
        for action in group["actions"]:
            allowed, confirm, reason = availability(action["kind"], mode, policy=policy)
            actions.append(
                {
                    **action,
                    "allowed": allowed,
                    "requires_confirm": confirm,
                    "reason": reason,
                }
            )
        groups.append(
            {"key": group["key"], "title": group["title"], "actions": actions}
        )
    return {
        "target_mode": mode,
        "scenario": graph["scenario"],
        "sim_permissive": bool(sim_permissive and mode == "SIMULATION"),
        "graph": graph,
        "groups": groups,
        "perception": {
            "available": bool((perception_inventory or {}).get("available")),
            "detection_count": int(
                (perception_inventory or {}).get("detection_count") or 0
            ),
            "mode": (perception_inventory or {}).get("mode"),
            "scan_gate": (perception_inventory or {}).get("scan_gate", {}),
            "health": (perception_inventory or {}).get("health", {}),
        },
    }


_OBJECT_CLASS_ES = {
    "ball": "pelota",
    "bottle": "botella",
    "box": "caja",
    "button": "boton",
    "cone": "cono",
    "backpack": "mochila",
    "chair": "silla",
    "cup": "taza",
    "person": "persona",
}
_MASCULINE_CLASSES = {"button", "cone"}
_COLOR_ES_FEMININE = {
    "red": "roja",
    "orange": "naranja",
    "yellow": "amarilla",
    "green": "verde",
    "blue": "azul",
    "purple": "morada",
    "black": "negra",
    "white": "blanca",
    "gray": "gris",
}
_COLOR_ES_MASCULINE = {
    **_COLOR_ES_FEMININE,
    "red": "rojo",
    "yellow": "amarillo",
    "purple": "morado",
    "black": "negro",
    "white": "blanco",
}
_ORDINAL_FEMININE_ES = ("primera", "segunda", "tercera", "cuarta", "quinta")
_ORDINAL_MASCULINE_ES = ("primer", "segundo", "tercer", "cuarto", "quinto")


def _dynamic_object_options(
    detections: list[dict[str, Any]],
    *,
    mode: str,
    policy: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    valid = [
        item
        for item in detections
        if isinstance(item, dict)
        and str(item.get("object_class") or "") in _OBJECT_CLASS_ES
    ]
    valid.sort(
        key=lambda item: (
            str(item.get("object_class") or ""),
            str(item.get("color") or ""),
            float(item.get("distance_m") or 999.0),
            str(item.get("object_id") or ""),
        )
    )
    totals: dict[tuple[str, str], int] = {}
    seen: dict[tuple[str, str], int] = {}
    for item in valid:
        key = (str(item.get("object_class")), str(item.get("color") or ""))
        totals[key] = totals.get(key, 0) + 1

    nav_allowed, nav_confirm, nav_reason = availability("nav", mode, policy=policy)
    options: list[dict[str, Any]] = []
    for item in valid:
        object_class = str(item.get("object_class"))
        color = str(item.get("color") or "")
        key = (object_class, color)
        seen[key] = seen.get(key, 0) + 1
        noun = _OBJECT_CLASS_ES[object_class]
        color_es = (
            _COLOR_ES_MASCULINE
            if object_class in _MASCULINE_CLASSES
            else _COLOR_ES_FEMININE
        ).get(color, color)
        ordinal = ""
        if totals[key] > 1:
            index = seen[key] - 1
            ordinals = (
                _ORDINAL_MASCULINE_ES
                if object_class in _MASCULINE_CLASSES
                else _ORDINAL_FEMININE_ES
            )
            ordinal = ordinals[index] if index < len(ordinals) else str(index + 1)
        target = " ".join(part for part in (ordinal, noun, color_es) if part)
        if object_class == "person":
            options.append(
                {
                    "type": "action",
                    "command": f"robot, que puedo hacer con la {target}",
                    "label": str(item.get("label") or target).replace("_", " "),
                    "kind": "query",
                    "allowed": True,
                    "requires_confirm": False,
                    "reason": "La persona detectada solo habilita interaccion social y acciones con permiso.",
                    "recommended": len(options) == 0,
                    "next_node": "cerca_objeto",
                    "object_id": item.get("object_id"),
                    "perception_confidence": item.get("confidence"),
                }
            )
            continue
        spatial = item.get("spatial_validation")
        spatial_reason = ""
        if isinstance(spatial, dict):
            spatial_reason = str(spatial.get("reason") or "")
        has_motion_contract = "motion_target_ready" in item or isinstance(spatial, dict)
        motion_ready = (
            bool(item.get("motion_target_ready"))
            if has_motion_contract
            else bool(item.get("validated", True))
        )
        ambiguous = bool(item.get("ambiguous"))
        allowed = nav_allowed and motion_ready and not ambiguous
        if not nav_allowed:
            reason = nav_reason
        elif ambiguous:
            reason = "Hay varios objetos parecidos: indica color, lado u orden."
        elif not motion_ready:
            reason = (
                spatial_reason
                or "Necesita validacion espacial antes de navegar hacia el objeto."
            )
        else:
            reason = nav_reason
        article = "al" if object_class in _MASCULINE_CLASSES else "a la"
        options.append(
            {
                "type": "action",
                "command": f"robot, acercate {article} {target}",
                "label": str(item.get("label") or target).replace("_", " "),
                "kind": "nav",
                "allowed": allowed,
                "requires_confirm": nav_confirm,
                "reason": reason,
                "recommended": len(options) == 0 and allowed,
                "next_node": "cerca_objeto",
                "object_id": item.get("object_id"),
                "perception_confidence": item.get("confidence"),
                "motion_target_ready": motion_ready,
                "spatial_validation": spatial if isinstance(spatial, dict) else None,
            }
        )
    return options


def _apply_discovery_inventory(
    graph: dict[str, Any],
    *,
    mode: str,
    policy: dict[str, Any] | None,
    inventory: dict[str, Any],
) -> None:
    """Convierte discovery en una experiencia orbital-first y data-driven."""

    if graph.get("scenario") != "lab_discovery":
        return
    detections = inventory.get("detections")
    if not isinstance(detections, list):
        detections = []
    scan_gate = inventory.get("scan_gate")
    if isinstance(scan_gate, dict) and bool(scan_gate.get("enabled")):
        scan_ready = bool(scan_gate.get("scan_ready"))
        scan_reason = str(scan_gate.get("reason") or "")
        scan_phase = str(scan_gate.get("phase") or "needs_scan")
    else:
        scan_ready = bool(inventory.get("available")) and bool(detections)
        scan_reason = ""
        scan_phase = "environment_ready" if scan_ready else "needs_scan"
    graph["scan_ready"] = scan_ready
    graph["scan_phase"] = scan_phase
    graph["scan_reason"] = scan_reason
    graph["continuations"]["explore_environment"] = "inicio"
    if not scan_ready:
        explore_allowed, explore_confirm, explore_reason = availability(
            "perception", mode, policy=policy
        )
        graph["nodes"]["reconocimiento"] = {
            "id": "reconocimiento",
            "label": "Actualizar el entorno",
            "hint": (
                scan_reason
                or (
                    "Necesito una imagen reciente de la camara orbital para actualizar "
                    "los objetos. Este paso no mueve el robot."
                )
            ),
            "parent": None,
            "options": [
                {
                    "type": "action",
                    "command": "robot, explora el laboratorio",
                    "label": "Actualizar vista orbital",
                    "kind": "query",
                    "allowed": explore_allowed,
                    "requires_confirm": explore_confirm,
                    "reason": explore_reason,
                    "recommended": True,
                    "next_node": "en_tarea",
                },
                {
                    "type": "action",
                    "command": "robot, estado",
                    "label": "Consultar estado",
                    "kind": "query",
                    "allowed": True,
                    "requires_confirm": False,
                    "reason": "",
                    "recommended": False,
                    "next_node": None,
                },
            ],
        }
        graph["start"] = "reconocimiento"
        return
    object_node = graph["nodes"].get("objetos")
    if object_node is not None:
        object_node["hint"] = (
            "Inventario construido. Elige una instancia detectada; si hay varias "
            "iguales se conserva su ordinal."
        )
        object_node["options"] = _dynamic_object_options(
            detections, mode=mode, policy=policy
        )


def all_commands() -> list[str]:
    """Todos los comandos del catalogo completo, en orden de grupos."""
    return [action["command"] for group in ACTION_GROUPS for action in group["actions"]]


def graph_commands(scenario: str = DEFAULT_SCENARIO) -> list[str]:
    """Comandos del grafo para un escenario (incluida seguridad)."""
    raw = _scenario_node_defs(
        scenario if scenario in SCENARIO_ENTITIES else DEFAULT_SCENARIO
    )
    seen: list[str] = []
    for node in raw.values():
        for option in node["options"]:
            command = option.get("command")
            if command and command not in seen:
                seen.append(command)
    for command in SAFETY_COMMANDS:
        if command not in seen:
            seen.append(command)
    return seen


# Compatibilidad: _NODES_BY_ID del escenario por defecto (algunos consumidores legacy).
_NODES_BY_ID: dict[str, dict[str, Any]] = _scenario_node_defs(DEFAULT_SCENARIO)


def scenario_marker_ids(scenario: str) -> list[str]:
    """Ids de marcador ArUco disponibles en un escenario (para tests/diagnostico)."""
    spec = SCENARIO_ENTITIES.get(scenario, SCENARIO_ENTITIES[DEFAULT_SCENARIO])
    ids: list[str] = []
    for key in spec["stations"]:
        marker = STATION_MARKER.get(key)
        if marker and marker not in ids:
            ids.append(marker)
    return ids
