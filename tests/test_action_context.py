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
    OBJECT_COMMANDS,
    SAFETY_COMMANDS,
    SCENARIO_ENTITIES,
    STATION_COMMANDS,
    STATION_MARKER,
    all_commands,
    build_action_context,
    build_interaction_graph,
    graph_commands,
    scenario_marker_ids,
)

# Fuente REAL de politicas y del catalogo de simulacion: no se duplican en el test.
from control_center.supervisor import REAL_MODE_POLICIES
from intent_parser import CommandAction, RuleIntentParser
from mock_hw import sim_catalog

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
    # Mapa completo (lab_semantic): 8 estaciones + volver a casa.
    assert zonas_branch["count"] == 9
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


def test_safety_exit_trio_always_offered_in_every_scenario() -> None:
    # El usuario NUNCA queda sin salida ni en estado de bloqueo: el trio
    # estado/parar/aborto-a-zona-segura esta siempre presente y permitido en
    # SIMULACION, en todos los mapas, y el nodo de parada 'detenido' existe.
    expected = {"robot, estado", "robot para", "robot, aborta a zona segura"}
    for scenario in SCENARIO_ENTITIES:
        graph = build_interaction_graph(
            "SIMULATION", scenario=scenario, real_mode_policies=REAL_MODE_POLICIES
        )
        safety_cmds = {s["command"] for s in graph["safety"]}
        assert expected <= safety_cmds, scenario
        assert all(s["allowed"] for s in graph["safety"]), scenario
        assert "detenido" in graph["nodes"], scenario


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


# --------------------------------------------------------------------------- #
# Completitud y realismo: el catalogo refleja el catalogo REAL del simulador
# y cada mapa expone exactamente sus entidades (anti-drift vs mock_hw.sim_catalog).
# --------------------------------------------------------------------------- #


def test_catalog_keys_mirror_real_sim_catalog() -> None:
    assert set(STATION_COMMANDS) == set(sim_catalog.STATIONS)
    assert set(OBJECT_COMMANDS) == set(sim_catalog.INTERACTABLE_OBJECTS)
    # Cada marcador del grafo tiene goal real navegable en sim_catalog.
    assert set(STATION_MARKER.values()) <= set(sim_catalog.MARKER_GOALS)
    # Y cada estacion con marcador navegable lo declara igual que sim_catalog.
    for key, marker in STATION_MARKER.items():
        assert sim_catalog.STATIONS[key].get("marker_id") == marker


def test_scenarios_mirror_real_sim_catalog() -> None:
    assert set(SCENARIO_ENTITIES) == set(sim_catalog.SCENARIOS)
    for name, spec in SCENARIO_ENTITIES.items():
        real = sim_catalog.SCENARIOS[name]
        assert set(spec["stations"]) == set(real["station_keys"]), name
        assert set(spec["objects"]) == set(real["interactable_keys"]), name


def test_every_scenario_graph_command_is_understood_by_parser() -> None:
    parser = RuleIntentParser()
    for scenario in SCENARIO_ENTITIES:
        unknown = [
            c
            for c in graph_commands(scenario)
            if parser.parse(c).action == CommandAction.UNKNOWN
        ]
        assert unknown == [], f"{scenario}: comandos no entendidos {unknown}"


def test_scenario_scopes_graph_to_its_real_entities() -> None:
    # lab_basic NO tiene vertido ni objetivo amarillo ni caja azul; lab_semantic si.
    basic = set(graph_commands("lab_basic"))
    assert "robot, ve a la zona de vertido" not in basic
    assert "robot, ve al objetivo amarillo" not in basic
    assert "robot, inspecciona la caja azul" not in basic
    # Pero las acciones universales siempre estan (movimiento, brazo, foto, parar).
    for universal in (
        "robot, avanza medio metro",
        "robot, sube el brazo",
        "robot, saca una foto",
        "robot para",
    ):
        assert universal in basic, universal
    full = set(graph_commands("lab_semantic"))
    assert "robot, ve a la zona de vertido" in full
    assert "robot, ve al objetivo amarillo" in full


def test_scenario_marker_ids_match_sim_catalog_goals() -> None:
    for scenario in SCENARIO_ENTITIES:
        for marker in scenario_marker_ids(scenario):
            assert marker in sim_catalog.MARKER_GOALS, (scenario, marker)


def test_start_node_few_options_in_every_scenario() -> None:
    for scenario in SCENARIO_ENTITIES:
        graph = build_interaction_graph(
            "SIMULATION", scenario=scenario, real_mode_policies=REAL_MODE_POLICIES
        )
        start = graph["nodes"][graph["start"]]
        assert 4 <= len(start["options"]) <= 6, scenario
