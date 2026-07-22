"""Cobertura del catalogo COMPLETO (objetos + zonas + marcas), dicho de varias
formas -> la misma accion del grafo, y yendo al sitio CORRECTO.

No es solo la pelota: garantiza que toda la red de posibilidades funciona y no
regresa. Las coords esperadas coinciden con mock_hw/sim_catalog (objetos por
approach_goal; zonas por su x/y).
"""

from __future__ import annotations

import pytest

from intent_parser import CommandAction, RuleIntentParser

PARSER = RuleIntentParser()


def _p(text: str):
    return PARSER.parse(text)


# --------------------------------------------------------------------------- #
# Objetos fisicos -> objetivo visual con coords reales (approach_goal)         #
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "phrase, expected_action, target, x, y",
    [
        (
            "acercate a la pelota naranja",
            CommandAction.FIND_VISUAL_TARGET,
            "orange_ball",
            -1.25,
            2.35,
        ),
        (
            "acercate a la velota naranja",
            CommandAction.FIND_VISUAL_TARGET,
            "orange_ball",
            -1.25,
            2.35,
        ),
        (
            "ve a la pelota naranja",
            CommandAction.FIND_VISUAL_TARGET,
            "orange_ball",
            -1.25,
            2.35,
        ),
        (
            "busca la pelota naranja",
            CommandAction.FIND_VISUAL_TARGET,
            "orange_ball",
            -1.25,
            2.35,
        ),
        (
            "dirigete a la botella verde",
            CommandAction.FIND_VISUAL_TARGET,
            "green_bottle",
            -2.15,
            0.35,
        ),
        ("inspecciona la caja azul", CommandAction.INSPECT, "blue_box", 1.25, 1.05),
        (
            "acercate al boton rojo",
            CommandAction.FIND_VISUAL_TARGET,
            "red_button",
            2.05,
            -0.65,
        ),
    ],
)
def test_objects_resolve_to_real_world_coords(
    phrase: str, expected_action: CommandAction, target: str, x: float, y: float
) -> None:
    c = _p(phrase)
    assert c.action == expected_action, phrase
    assert c.parameters["target_name"] == target, phrase
    assert c.parameters["x_m"] == x and c.parameters["y_m"] == y, phrase


# --------------------------------------------------------------------------- #
# Zonas con nombre -> coords de sim_catalog (dicho de varias formas)          #
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "phrase, action, x, y",
    [
        ("ve a la zona de inspeccion", CommandAction.GO_TO_POSE, 1.0, 2.0),
        ("llevame a la zona segura", CommandAction.GO_TO_POSE, 0.6, 0.6),
        ("ve a la zona de vertido", CommandAction.GO_TO_POSE, 1.85, -1.35),
        ("navega al laberinto", CommandAction.GO_TO_POSE, 0.25, -1.55),
        ("ve al punto 32", CommandAction.GO_TO_POSE, -1.05, 2.15),
        ("ve a la estacion de carga", CommandAction.GO_TO_CHARGING_STATION, -1.5, -1.2),
    ],
)
def test_zones_resolve_to_catalog_coords(
    phrase: str, action: CommandAction, x: float, y: float
) -> None:
    c = _p(phrase)
    assert c.action == action, phrase
    assert c.parameters["x_m"] == x and c.parameters["y_m"] == y, phrase


def test_return_home_resolves_to_the_shared_safe_zone() -> None:
    command = _p("vuelve a casa")

    assert command.action is CommandAction.RETURN_HOME
    assert command.parameters == {"x_m": 0.6, "y_m": 0.6, "yaw_deg": 0.0}


# --------------------------------------------------------------------------- #
# Marcas / acciones del grafo: misma intencion dicha de varias formas         #
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "phrase, action",
    [
        ("acercate al marcador aruco 23", CommandAction.APPROACH_MARKER),
        ("aproximate al marcador 5", CommandAction.APPROACH_MARKER),
        ("recoge la muestra del marcador aruco 1", CommandAction.PICK_MARKER_OBJECT),
        ("patrulla las zonas peligrosas", CommandAction.PATROL_HAZARDOUS_ZONES),
        ("explora el laboratorio", CommandAction.EXPLORE_ENVIRONMENT),
        ("vuelve a casa", CommandAction.RETURN_HOME),
        ("gira 90 grados a la derecha", CommandAction.TURN_RIGHT),
        ("avanza medio metro", CommandAction.MOVE_FORWARD),
        ("saca una foto", CommandAction.TAKE_SNAPSHOT),
        ("abre la pinza", CommandAction.GRIPPER_OPEN),
        ("para", CommandAction.STOP),
        ("aborta a zona segura", CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE),
    ],
)
def test_graph_actions_recognized(phrase: str, action: CommandAction) -> None:
    assert _p(phrase).action == action, phrase


def test_nothing_relevant_falls_to_unknown() -> None:
    # Una frase sin accion del grafo cae a UNKNOWN (para clarificacion futura).
    assert _p("cuentame un chiste").action == CommandAction.UNKNOWN
