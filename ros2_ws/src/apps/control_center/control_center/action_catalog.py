"""Catalogo y grafo de interaccion guiado para el Centro de Control.

Este modulo es la FUENTE DE VERDAD del grafo de acciones de la UI. Expone:

* ``ACTION_GROUPS``: catalogo plano de acciones (command/label/kind). Es el unico
  sitio donde viven los comandos; el frontend NO debe duplicarlo.
* ``availability()``: regla dual-mode que, dada una clase de accion y el modo
  activo (SIMULACION / HARDWARE_*), decide allowed/requires_confirm/reason. La
  politica de modo (movement/requires_*) se RECIBE como parametro (la define
  ``control_center.supervisor.REAL_MODE_POLICIES``), de modo que no se duplica ni
  se crea ciclo de imports.
* ``INTERACTION_NODES`` + ``build_interaction_graph()``: un grafo contextual de
  "momentos" del robot. Cada nodo muestra POCAS opciones (3-7): ramas para abrir
  sub-contextos y acciones concretas. Al ejecutar una accion se sugiere el nodo
  siguiente (``next``), permitiendo regresiones via ``parent``/historial. Asi la
  UI guia al usuario en vez de mostrar cientos de botones.

Los comandos coinciden exactamente con lo que entiende el parser cerrado
(tests anti-drift en tests/test_action_context.py).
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

ACTION_GROUPS: list[dict[str, Any]] = [
    {
        "key": "zonas",
        "title": "Zonas",
        "actions": [
            {
                "command": "robot, ve a la zona de inspeccion",
                "label": "Zona inspeccion",
                "kind": "nav",
            },
            {
                "command": "robot, ve a la estacion de carga",
                "label": "Estacion de carga",
                "kind": "nav",
            },
            {
                "command": "robot, ve a la zona segura",
                "label": "Zona segura",
                "kind": "nav",
            },
            {
                "command": "robot, ve a la zona de vertido",
                "label": "Zona de vertido",
                "kind": "nav",
            },
            {"command": "robot, ve al laberinto", "label": "Laberinto", "kind": "nav"},
            {"command": "robot, ve al punto 32", "label": "Punto 32", "kind": "nav"},
            {
                "command": "robot, vuelve a casa",
                "label": "Volver a casa",
                "kind": "nav",
            },
        ],
    },
    {
        "key": "objetos",
        "title": "Objetos",
        "actions": [
            {
                "command": "robot, acercate a la pelota naranja",
                "label": "Pelota naranja",
                "kind": "nav",
            },
            {
                "command": "robot, ve a la botella verde",
                "label": "Botella verde",
                "kind": "nav",
            },
            {
                "command": "robot, inspecciona la caja azul",
                "label": "Caja azul",
                "kind": "nav",
            },
            {
                "command": "robot, acercate al boton rojo",
                "label": "Boton rojo",
                "kind": "nav",
            },
        ],
    },
    {
        "key": "marcas",
        "title": "Marcas ArUco",
        "actions": [
            {
                "command": "robot, acercate al marcador aruco 23",
                "label": "Acercar a marca 23",
                "kind": "nav",
            },
            {
                "command": "robot, inspecciona el marcador 32",
                "label": "Inspeccionar marca 32",
                "kind": "nav",
            },
            {
                "command": "robot, recoge la muestra del marcador 1",
                "label": "Recoger muestra marca 1",
                "kind": "task",
            },
        ],
    },
    {
        "key": "movimiento",
        "title": "Movimiento",
        "actions": [
            {
                "command": "robot, avanza medio metro",
                "label": "Avanzar 0.5 m",
                "kind": "move",
            },
            {
                "command": "robot, retrocede 20 centimetros",
                "label": "Retroceder 20 cm",
                "kind": "move",
            },
            {
                "command": "robot, gira 90 grados a la izquierda",
                "label": "Girar izquierda",
                "kind": "move",
            },
            {
                "command": "robot, gira 90 grados a la derecha",
                "label": "Girar derecha",
                "kind": "move",
            },
        ],
    },
    {
        "key": "brazo",
        "title": "Brazo y vision",
        "actions": [
            {"command": "robot, abre la pinza", "label": "Abrir pinza", "kind": "arm"},
            {
                "command": "robot, cierra la pinza",
                "label": "Cerrar pinza",
                "kind": "arm",
            },
            {"command": "robot, sube el brazo", "label": "Subir brazo", "kind": "arm"},
            {
                "command": "robot, recoge el brazo",
                "label": "Recoger brazo",
                "kind": "arm",
            },
            {
                "command": "robot, saca una foto",
                "label": "Sacar foto",
                "kind": "perception",
            },
        ],
    },
    {
        "key": "tareas",
        "title": "Tareas y seguridad",
        "actions": [
            {
                "command": "robot, patrulla las zonas peligrosas",
                "label": "Patrulla peligros",
                "kind": "task",
            },
            {
                "command": "robot, explora el laboratorio",
                "label": "Explorar",
                "kind": "task",
            },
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

# Acciones sin movimiento del robot: siempre disponibles en cualquier modo.
_ALWAYS_ALLOWED = {"query", "stop", "perception"}

# Indice command -> {command,label,kind} para que el grafo referencie comandos
# sin duplicar etiquetas/clases (anti-drift).
_ACTION_BY_COMMAND: dict[str, dict[str, Any]] = {
    action["command"]: action for group in ACTION_GROUPS for action in group["actions"]
}

# Acciones de seguridad: siempre visibles fuera del grafo (estado / parada / aborto).
SAFETY_COMMANDS = [
    "robot, estado",
    "robot para",
    "robot, aborta a zona segura",
]


def availability(
    kind: str, target_mode: str, *, policy: dict[str, Any] | None = None
) -> tuple[bool, bool, str]:
    """Devuelve (allowed, requires_confirm, reason) para una accion en un modo.

    Reglas dual-mode derivadas de las politicas reales:
      - query/stop/perception: siempre permitido (no mueven el robot).
      - SIMULATION: todo permitido y sin confirmacion (la capa de seguridad lo relaja).
      - IDLE / sin politica: bloqueado (aun no hay runtime).
      - HARDWARE: segun movement del modo (blocked / micro / mapped / full) y
        requires_presence -> confirmacion.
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
    if kind in {"nav", "task"}:
        if movement in {"mapped", "full"}:
            return True, confirm, ""
        return False, False, "Requiere un modo con mapa validado"
    return False, False, ""


# --------------------------------------------------------------------------- #
# Grafo de interaccion guiado (momentos del robot)
#
# Cada nodo declara opciones que pueden ser:
#   - rama:   {"to": <node_id>, "label": ..., "recommended"?: bool}
#   - accion: {"command": <command>, "next"?: <node_id>, "recommended"?: bool}
# Las acciones heredan label/kind del catalogo. El builder las anota con
# allowed/requires_confirm/reason segun el modo. ``parent`` permite regresar.
# --------------------------------------------------------------------------- #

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
            {
                "command": "robot, ve a la zona de inspeccion",
                "next": "en_zona",
                "recommended": True,
            },
            {"command": "robot, ve a la estacion de carga", "next": "en_zona"},
            {"command": "robot, ve a la zona segura", "next": "en_zona"},
            {"command": "robot, ve a la zona de vertido", "next": "en_zona"},
        ],
    },
    {
        "id": "zonas_transito",
        "label": "Transito y vuelta",
        "hint": "Puntos de paso y regreso a la base.",
        "parent": "zonas",
        "options": [
            {
                "command": "robot, ve al laberinto",
                "next": "en_zona",
                "recommended": True,
            },
            {"command": "robot, ve al punto 32", "next": "en_zona"},
            {"command": "robot, vuelve a casa", "next": "inicio"},
        ],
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
                "command": "robot, acercate a la pelota naranja",
                "next": "cerca_objeto",
                "recommended": True,
            },
            {"command": "robot, ve a la botella verde", "next": "cerca_objeto"},
            {"command": "robot, inspecciona la caja azul", "next": "cerca_objeto"},
            {"command": "robot, acercate al boton rojo", "next": "cerca_objeto"},
        ],
    },
    {
        "id": "cerca_objeto",
        "label": "Junto al objeto",
        "hint": "Estas junto al objeto. Observa o usa el brazo.",
        "parent": "objetos",
        "options": [
            {"command": "robot, saca una foto", "recommended": True},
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
            {
                "command": "robot, acercate al marcador aruco 23",
                "next": "cerca_marca",
                "recommended": True,
            },
            {"command": "robot, inspecciona el marcador 32", "next": "cerca_marca"},
            {
                "command": "robot, recoge la muestra del marcador 1",
                "next": "cerca_marca",
            },
        ],
    },
    {
        "id": "cerca_marca",
        "label": "En la marca",
        "hint": "Documenta la marca o recoge la muestra con el brazo.",
        "parent": "marcas",
        "options": [
            {"command": "robot, saca una foto", "recommended": True},
            {"command": "robot, recoge la muestra del marcador 1"},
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
            {"command": "robot, avanza medio metro", "recommended": True},
            {"command": "robot, retrocede 20 centimetros"},
            {"command": "robot, gira 90 grados a la izquierda"},
            {"command": "robot, gira 90 grados a la derecha"},
        ],
    },
    {
        "id": "brazo",
        "label": "Brazo y vision",
        "hint": "Prepara el brazo, abre/cierra la pinza o saca una foto.",
        "parent": "inicio",
        "options": [
            {"command": "robot, sube el brazo", "recommended": True},
            {"command": "robot, abre la pinza"},
            {"command": "robot, cierra la pinza"},
            {"command": "robot, recoge el brazo"},
            {"command": "robot, saca una foto"},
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
            {"command": "robot, vuelve a casa"},
            {"to": "inicio", "label": "Volver al inicio"},
        ],
    },
]

_NODES_BY_ID: dict[str, dict[str, Any]] = {
    node["id"]: node for node in INTERACTION_NODES
}
START_NODE = "inicio"

# Mapa accion-de-runtime -> nodo de continuacion. Cuando una accion del robot
# COMPLETA (telemetria real), el grafo abre el contexto siguiente, tanto si la
# orden vino por voz como por la UI. Las claves son valores de
# intent_parser.CommandAction (test anti-drift); los valores, ids de nodo.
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


def _reachable_action_commands(
    node_id: str, _seen: set[str] | None = None
) -> list[str]:
    """Comandos de accion alcanzables desde un nodo siguiendo ramas (sin ciclos).

    Permite contar cuantas acciones cuelgan de una rama y decidir si atenuarla
    (rama gris solo si NINGUNA de sus acciones, a cualquier profundidad, es posible
    en el modo actual).
    """
    seen = set() if _seen is None else _seen
    if node_id in seen:
        return []
    seen.add(node_id)
    node = _NODES_BY_ID.get(node_id)
    if not node:
        return []
    commands: list[str] = []
    for option in node["options"]:
        if "to" in option:
            commands.extend(_reachable_action_commands(option["to"], seen))
        elif option.get("command"):
            commands.append(option["command"])
    return commands


def _build_node(
    node: dict[str, Any], mode: str, policy: dict[str, Any] | None
) -> dict[str, Any]:
    options: list[dict[str, Any]] = []
    for option in node["options"]:
        if "to" in option:
            target = option["to"]
            reachable = _reachable_action_commands(target)
            # Una rama se atenua solo si NINGUNA accion alcanzable (a cualquier
            # profundidad) es posible en el modo actual.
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


def build_interaction_graph(
    target_mode: str,
    *,
    real_mode_policies: dict[str, Any] | None = None,
    sim_permissive: bool = False,
) -> dict[str, Any]:
    """Grafo de interaccion anotado para el modo activo (dual-mode)."""
    mode = (target_mode or "IDLE").upper()
    policy = (real_mode_policies or {}).get(mode)
    nodes = {node["id"]: _build_node(node, mode, policy) for node in INTERACTION_NODES}
    safety = [
        _annotate_action(
            command, mode=mode, policy=policy, recommended=False, next_node=None
        )
        for command in SAFETY_COMMANDS
    ]
    return {
        "start": START_NODE,
        "emergency_node": "detenido",
        "continuations": dict(ACTION_TO_CONTINUATION),
        "nodes": nodes,
        "safety": safety,
    }


def build_action_context(
    target_mode: str,
    *,
    real_mode_policies: dict[str, Any] | None = None,
    sim_permissive: bool = False,
) -> dict[str, Any]:
    """Contexto completo para la UI: grafo guiado + catalogo plano (fuente unica).

    El frontend dibuja el grafo (``graph``); ``groups`` queda como detalle tecnico
    plegable (catalogo completo), servido desde la misma fuente para no duplicar.
    """
    mode = (target_mode or "IDLE").upper()
    policy = (real_mode_policies or {}).get(mode)
    graph = build_interaction_graph(
        mode, real_mode_policies=real_mode_policies, sim_permissive=sim_permissive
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
        "sim_permissive": bool(sim_permissive and mode == "SIMULATION"),
        "graph": graph,
        "groups": groups,
    }


def all_commands() -> list[str]:
    """Todos los comandos del catalogo, en orden de grupos."""
    return [action["command"] for group in ACTION_GROUPS for action in group["actions"]]


def graph_commands() -> list[str]:
    """Comandos referenciados por el grafo de interaccion (incluida seguridad)."""
    seen: list[str] = []
    for node in INTERACTION_NODES:
        for option in node["options"]:
            command = option.get("command")
            if command and command not in seen:
                seen.append(command)
    for command in SAFETY_COMMANDS:
        if command not in seen:
            seen.append(command)
    return seen
