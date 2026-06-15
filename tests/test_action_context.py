"""Grafo de interaccion guiado dual-mode: estructura coherente, sin drift respecto
al parser ni al catalogo, y disponibilidad correcta por modo (SIMULACION libre /
HARDWARE_* gateado segun la politica REAL del supervisor).

Anti-drift (prompt 4 de la auditoria):
  - cada comando del contexto parsea a una intencion != UNKNOWN,
  - cada comando dinamico vive en el catalogo (fuente unica),
  - las politicas de modo se IMPORTAN de control_center.supervisor (no se duplican).
"""

from __future__ import annotations

from control_center.action_catalog import (
    ACTION_GROUPS,
    ACTION_TO_CONTINUATION,
    SAFETY_COMMANDS,
    all_commands,
    build_action_context,
    build_interaction_graph,
    graph_commands,
)

# Fuente REAL de politicas: no se duplica en el test.
from control_center.supervisor import REAL_MODE_POLICIES
from intent_parser import CommandAction, RuleIntentParser

_CATALOG_COMMANDS = set(all_commands())


def _ctx(mode: str) -> dict:
    return build_action_context(mode, real_mode_policies=REAL_MODE_POLICIES)


def _actions_by_command(graph: dict) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for node in graph["nodes"].values():
        for option in node["options"]:
            if option["type"] == "action":
                found.setdefault(option["command"], option)
    for safe in graph["safety"]:
        found.setdefault(safe["command"], safe)
    return found


# --------------------------------------------------------------------------- #
# Estructura del grafo (independiente del modo)
# --------------------------------------------------------------------------- #


def test_start_node_has_few_options() -> None:
    graph = build_interaction_graph("SIMULATION", real_mode_policies=REAL_MODE_POLICIES)
    start = graph["nodes"][graph["start"]]
    assert (
        4 <= len(start["options"]) <= 6
    ), "el nodo inicial debe guiar con 4-6 opciones"


def test_graph_is_fully_connected_and_consistent() -> None:
    graph = build_interaction_graph("SIMULATION", real_mode_policies=REAL_MODE_POLICIES)
    nodes = graph["nodes"]
    # Referencias (ramas + next_node) y parents apuntan a nodos existentes.
    for node in nodes.values():
        if node["parent"] is not None:
            assert node["parent"] in nodes, node["id"]
        for option in node["options"]:
            if option["type"] == "branch":
                assert option["to"] in nodes, option
            elif option.get("next_node"):
                assert option["next_node"] in nodes, option
    # Todo nodo es alcanzable desde el inicio (ramas o next_node).
    reachable = {graph["start"]}
    frontier = [graph["start"]]
    while frontier:
        current = frontier.pop()
        for option in nodes[current]["options"]:
            target = (
                option["to"] if option["type"] == "branch" else option.get("next_node")
            )
            if target and target not in reachable:
                reachable.add(target)
                frontier.append(target)
    assert reachable == set(nodes), f"nodos inalcanzables: {set(nodes) - reachable}"


def test_options_have_required_fields() -> None:
    graph = build_interaction_graph("SIMULATION", real_mode_policies=REAL_MODE_POLICIES)
    for node in graph["nodes"].values():
        assert node["id"] and node["label"] and node["hint"]
        for option in node["options"]:
            if option["type"] == "branch":
                assert {"type", "to", "label", "recommended", "allowed"} <= set(option)
            else:
                assert {
                    "type",
                    "command",
                    "label",
                    "kind",
                    "allowed",
                    "requires_confirm",
                    "reason",
                    "recommended",
                    "next_node",
                } <= set(option)


# --------------------------------------------------------------------------- #
# Anti-drift parser / catalogo
# --------------------------------------------------------------------------- #


def test_every_graph_command_is_understood_by_parser() -> None:
    parser = RuleIntentParser()
    unknown = [
        c for c in graph_commands() if parser.parse(c).action == CommandAction.UNKNOWN
    ]
    assert unknown == [], f"comandos del grafo no entendidos: {unknown}"


def test_every_graph_command_lives_in_catalog() -> None:
    missing = [c for c in graph_commands() if c not in _CATALOG_COMMANDS]
    assert missing == [], f"comandos del grafo fuera del catalogo (drift): {missing}"


def test_graph_covers_entire_catalog() -> None:
    # Cobertura TOTAL (no solo subset): cada comando del catalogo es alcanzable.
    assert set(graph_commands()) == _CATALOG_COMMANDS


def test_branch_options_report_action_count() -> None:
    graph = build_interaction_graph("SIMULATION", real_mode_policies=REAL_MODE_POLICIES)
    inicio = graph["nodes"]["inicio"]
    zonas_branch = next(o for o in inicio["options"] if o.get("to") == "zonas")
    # 'zonas' agrupa 4 zonas de trabajo + 3 de transito.
    assert zonas_branch["count"] == 7
    for node in graph["nodes"].values():
        for option in node["options"]:
            if option["type"] == "branch":
                assert option["count"] >= 1


def test_safety_commands_are_in_catalog() -> None:
    assert set(SAFETY_COMMANDS) <= _CATALOG_COMMANDS


def test_continuation_map_has_no_drift() -> None:
    valid_actions = {action.value for action in CommandAction}
    nodes = build_interaction_graph(
        "SIMULATION", real_mode_policies=REAL_MODE_POLICIES
    )["nodes"]
    for action, node in ACTION_TO_CONTINUATION.items():
        assert action in valid_actions, f"accion de runtime desconocida: {action}"
        assert node in nodes, f"nodo de continuacion inexistente: {node}"


def test_graph_exposes_continuations() -> None:
    graph = build_interaction_graph("SIMULATION", real_mode_policies=REAL_MODE_POLICIES)
    assert graph["continuations"]["go_to_pose"] == "en_zona"
    assert graph["continuations"]["find_visual_target"] == "cerca_objeto"
    assert graph["continuations"]["explore_environment"] == "en_tarea"


# --------------------------------------------------------------------------- #
# Disponibilidad dual-mode (politicas REALES del supervisor)
# --------------------------------------------------------------------------- #


def test_simulation_allows_everything_but_keeps_context() -> None:
    ctx = build_action_context(
        "SIMULATION", real_mode_policies=REAL_MODE_POLICIES, sim_permissive=True
    )
    assert ctx["sim_permissive"] is True
    actions = _actions_by_command(ctx["graph"])
    assert actions, "grafo sin acciones"
    for action in actions.values():
        assert action["allowed"] is True, action["command"]
        assert action["requires_confirm"] is False, action["command"]
    # Sigue guiando: arranca en 'inicio' con ramas y recomendaciones.
    assert ctx["graph"]["start"] == "inicio"


def test_safety_always_available_in_every_mode() -> None:
    for mode in ["IDLE", "SIMULATION", *REAL_MODE_POLICIES]:
        graph = build_interaction_graph(mode, real_mode_policies=REAL_MODE_POLICIES)
        for safe in graph["safety"]:
            assert safe["allowed"] is True, (mode, safe["command"])
            assert safe["requires_confirm"] is False, (mode, safe["command"])


def test_hardware_safe_lab_is_read_only() -> None:
    actions = _actions_by_command(_ctx("HARDWARE_SAFE_LAB")["graph"])
    assert actions["robot, estado"]["allowed"] is True
    assert actions["robot para"]["allowed"] is True
    assert actions["robot, saca una foto"]["allowed"] is True
    # Sin movimiento real: nav / move / arm / task bloqueados.
    assert actions["robot, ve a la zona segura"]["allowed"] is False
    assert actions["robot, avanza medio metro"]["allowed"] is False
    assert actions["robot, abre la pinza"]["allowed"] is False
    assert actions["robot, patrulla las zonas peligrosas"]["allowed"] is False


def test_hardware_micro_lab_allows_micro_and_arm_with_confirm_no_big_routes() -> None:
    actions = _actions_by_command(_ctx("HARDWARE_MICRO_LAB")["graph"])
    move = actions["robot, avanza medio metro"]
    assert move["allowed"] is True and move["requires_confirm"] is True
    arm = actions["robot, sube el brazo"]
    assert arm["allowed"] is True and arm["requires_confirm"] is True
    # Sin mapa validado: nada de rutas grandes ni tareas autonomas.
    assert actions["robot, ve a la zona segura"]["allowed"] is False
    assert actions["robot, patrulla las zonas peligrosas"]["allowed"] is False


def test_hardware_mapped_lab_allows_navigation_with_confirm() -> None:
    actions = _actions_by_command(_ctx("HARDWARE_MAPPED_LAB")["graph"])
    nav = actions["robot, ve a la zona segura"]
    assert nav["allowed"] is True and nav["requires_confirm"] is True
    task = actions["robot, patrulla las zonas peligrosas"]
    assert task["allowed"] is True and task["requires_confirm"] is True


def test_idle_blocks_movement_but_allows_safe_actions() -> None:
    actions = _actions_by_command(_ctx("IDLE")["graph"])
    assert actions["robot, estado"]["allowed"] is True
    assert actions["robot, saca una foto"]["allowed"] is True
    blocked = actions["robot, ve a la zona segura"]
    assert blocked["allowed"] is False and blocked["reason"]


def test_blocked_actions_explain_why() -> None:
    # Prompt 3: los bloqueos se muestran con explicacion (reason no vacio).
    actions = _actions_by_command(_ctx("HARDWARE_SAFE_LAB")["graph"])
    blocked = [a for a in actions.values() if not a["allowed"]]
    assert blocked, "se esperaban acciones bloqueadas en modo seguro"
    for action in blocked:
        assert action["reason"], action["command"]


def test_catalog_groups_still_served_as_technical_detail() -> None:
    # 'groups' sigue disponible (detalle tecnico plegable) desde la misma fuente.
    ctx = _ctx("SIMULATION")
    keys = {group["key"] for group in ctx["groups"]}
    assert {"zonas", "objetos", "marcas", "movimiento", "brazo", "tareas"} == keys
    catalog_in_groups = {
        action["command"] for group in ACTION_GROUPS for action in group["actions"]
    }
    assert catalog_in_groups == _CATALOG_COMMANDS
