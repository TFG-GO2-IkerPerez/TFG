"""El panel de acciones de la UI es un GRAFO guiado contextual (Brujula de Mision),
no una botonera estatica: el contenedor existe, el frontend lo pinta desde
/api/control/action-context (fuente de verdad) y NO duplica el catalogo estatico.
Tambien se preserva el invariante de voz: la previsualizacion no habla.
"""

from __future__ import annotations

import re
from pathlib import Path

from control_center.action_catalog import all_commands
from intent_parser import CommandAction, RuleIntentParser

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "ros2_ws/src/apps/control_center/control_center/static"
CONTROL_HTML = STATIC / "control.html"
CONTROL_JS = STATIC / "control.js"


def test_action_graph_panel_has_dynamic_containers() -> None:
    html = CONTROL_HTML.read_text(encoding="utf-8")
    for marker in (
        'id="action-graph"',
        'id="action-graph-mode"',
        'id="action-graph-scenario"',
        'id="action-graph-trail"',
        'id="action-graph-here-label"',
        'id="action-graph-hint"',
        'id="action-graph-options"',
        'id="action-graph-blocked"',
        'id="action-graph-safety"',
        'id="action-graph-catalog"',
    ):
        assert marker in html, marker


def test_frontend_renders_graph_from_backend_endpoint() -> None:
    js = CONTROL_JS.read_text(encoding="utf-8")
    # El grafo se pinta desde el endpoint (fuente de verdad), no de datos hardcodeados.
    assert "/api/control/action-context" in js
    for fn in (
        "refreshActionGraph",
        "renderActionGraph",
        "buildActionCard",
        "syncActionGraph",
    ):
        assert fn in js, fn


def test_frontend_persists_trail_and_is_accessible() -> None:
    js = CONTROL_JS.read_text(encoding="utf-8")
    html = CONTROL_HTML.read_text(encoding="utf-8")
    # El breadcrumb sobrevive a un refresco del navegador (sessionStorage).
    assert "sessionStorage" in js
    # Region aria-live que anuncia el cambio de contexto a lectores de pantalla.
    assert 'id="action-graph-live"' in html
    assert 'aria-live="polite"' in html


def test_frontend_does_not_duplicate_static_catalog() -> None:
    html = CONTROL_HTML.read_text(encoding="utf-8")
    static_commands = set(re.findall(r'data-command="([^"]+)"', html))
    catalog = set(all_commands())
    # Solo quedan unas pocas sugerencias rapidas; el catalogo completo (zonas, brazo,
    # marcas, aborto...) lo sirve el backend y lo pinta el grafo, no botones estaticos.
    assert len(static_commands) <= 8, f"demasiados botones estaticos: {static_commands}"
    catalog_only = {
        "robot, ve a la zona de inspeccion",
        "robot, sube el brazo",
        "robot, abre la pinza",
        "robot, aborta a zona segura",
    }
    leaked = catalog_only & static_commands
    assert leaked == set(), f"catalogo duplicado en HTML estatico: {leaked}"
    # Y el grafo (backend) cubre de sobra el catalogo completo que antes era estatico.
    assert len(catalog) > len(static_commands)


def test_remaining_quick_commands_map_to_real_actions() -> None:
    html = CONTROL_HTML.read_text(encoding="utf-8")
    commands = re.findall(r'data-command="([^"]+)"', html)
    parser = RuleIntentParser()
    unknown = [c for c in commands if parser.parse(c).action == CommandAction.UNKNOWN]
    assert unknown == [], f"sugerencias de la UI no entendidas por el parser: {unknown}"


def test_action_graph_is_a_controller_not_only_preview() -> None:
    html = CONTROL_HTML.read_text(encoding="utf-8")
    js = CONTROL_JS.read_text(encoding="utf-8")
    # El grafo manda ordenes reales: barra de confirmacion in-situ + ejecucion.
    for marker in (
        'id="action-graph-confirm"',
        'id="action-graph-execute"',
        'id="action-graph-cancel"',
    ):
        assert marker in html, marker
    # query/stop/perception se ejecutan directas; el resto previsualiza y confirma.
    assert "ACTION_GRAPH_INSTANT_KINDS" in js
    assert "executeImmediateText" in js
    assert "showActionGraphConfirm" in js
    # Sigue respetando el invariante: la previsualizacion no habla.
    assert "previewTextCommand(option.command)" in js


def test_dialogue_preview_does_not_auto_speak() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    assert "setRobotResponse(dialogue.spoken_response, { speak: false });" in control_js
    assert (
        "setRobotResponse(dialogue.spoken_response, { speak: true });" not in control_js
    )


def test_simulation_ready_message_is_contextual_for_semantic_map() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    assert "function simulationReadyMessage" in control_js
    assert "lab_semantic" in control_js
    assert "ruta guiada de objetos" in control_js
    assert "demo guiada de capacidades" in control_js
    assert "botella, pelota, caja y boton" in control_js


def test_action_cards_do_not_advance_graph_before_runtime_completion() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    run_body = re.search(
        r"function actionGraphRun\(option, card\) \{(?P<body>.*?)\n\}",
        control_js,
        flags=re.S,
    )
    assert run_body, "No se encontro actionGraphRun"
    assert "previewTextCommand(option.command)" in run_body.group("body")
    assert "actionGraphGoTo(option.next_node)" not in run_body.group("body")
    assert 'phase === "completed"' in control_js
    assert "actionGraphJumpTo(nextNode)" in control_js


def test_runtime_suggested_next_actions_are_resolved_safely() -> None:
    control_js = CONTROL_JS.read_text(encoding="utf-8")

    assert "const HRI_SUGGESTION_ACTIONS" in control_js
    assert "function resolveRuntimeSuggestion" in control_js
    for suggestion_id in (
        "new_task",
        "retry_safe",
        "safe_alternatives",
        "emergency_abort_to_safe_zone",
        "explore_environment",
        "find_visual_target",
    ):
        assert suggestion_id in control_js

    # Los ids conocidos se vuelven chips clicables con frase cerrada; los ids
    # abstractos o futuros no desaparecen, pero quedan deshabilitados para no
    # parecer ordenes ejecutables sin contrato.
    assert "clickable: true" in control_js
    assert "clickable: false" in control_js
    assert 'chip.dataset.kind = "informative"' in control_js
    assert (
        'chip.title = suggestion.phrase || "Sugerencia informativa del runtime";'
        in control_js
    )
    assert "HRI_SUGGESTION_PHRASES" not in control_js
