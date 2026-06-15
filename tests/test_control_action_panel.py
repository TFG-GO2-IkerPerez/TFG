"""El panel de acciones de la UI existe y TODOS sus botones mapean a una accion
real del grafo (ninguno cae a UNKNOWN). Garantiza una botonera completa y usable
que funciona tanto de guia de voz como de control manual (sim y robot real).
"""

from __future__ import annotations

import re
from pathlib import Path

from intent_parser import CommandAction, RuleIntentParser

REPO = Path(__file__).resolve().parents[1]
CONTROL_HTML = (
    REPO / "ros2_ws/src/apps/control_center/control_center/static/control.html"
)


def test_action_graph_panel_present_with_grouped_commands() -> None:
    html = CONTROL_HTML.read_text(encoding="utf-8")
    assert 'id="action-graph"' in html
    for cmd in (
        "ve a la zona de inspeccion",
        "acercate a la pelota naranja",
        "ve a la botella verde",
        "acercate al marcador aruco 23",
        "abre la pinza",
        "sube el brazo",
        "patrulla las zonas peligrosas",
        "aborta a zona segura",
    ):
        assert f'data-command="robot, {cmd}"' in html, cmd


def test_every_panel_button_maps_to_a_real_action() -> None:
    html = CONTROL_HTML.read_text(encoding="utf-8")
    commands = re.findall(r'data-command="([^"]+)"', html)
    assert commands, "no hay botones data-command en la UI"
    parser = RuleIntentParser()
    unknown = [c for c in commands if parser.parse(c).action == CommandAction.UNKNOWN]
    assert unknown == [], f"comandos de la UI no entendidos por el parser: {unknown}"


def test_dialogue_preview_does_not_auto_speak() -> None:
    control_js = (
        REPO / "ros2_ws/src/apps/control_center/control_center/static/control.js"
    ).read_text(encoding="utf-8")

    assert "setRobotResponse(dialogue.spoken_response, { speak: false });" in control_js
    assert (
        "setRobotResponse(dialogue.spoken_response, { speak: true });" not in control_js
    )
