"""Cobertura del catalogo COMPLETO (objetos + zonas + marcas), dicho de varias
formas -> la misma accion del grafo, y yendo al sitio CORRECTO.

No es solo la pelota: garantiza que toda la red de posibilidades funciona y no
regresa. Las coords esperadas coinciden con mock_hw/sim_catalog (objetos por
approach_goal; zonas por su x/y).
"""

from __future__ import annotations

import pytest

from intent_parser import CommandAction, RuleIntentParser
from intent_parser.reference_catalog import object_approach_pose, station_pose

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
            object_approach_pose("orange", "ball")["x_m"],
            object_approach_pose("orange", "ball")["y_m"],
        ),
        (
            "acercate a la velota naranja",
            CommandAction.FIND_VISUAL_TARGET,
            "orange_ball",
            object_approach_pose("orange", "ball")["x_m"],
            object_approach_pose("orange", "ball")["y_m"],
        ),
        (
            "ve a la pelota naranja",
            CommandAction.FIND_VISUAL_TARGET,
            "orange_ball",
            object_approach_pose("orange", "ball")["x_m"],
            object_approach_pose("orange", "ball")["y_m"],
        ),
        (
            "busca la pelota naranja",
            CommandAction.FIND_VISUAL_TARGET,
            "orange_ball",
            object_approach_pose("orange", "ball")["x_m"],
            object_approach_pose("orange", "ball")["y_m"],
        ),
        (
            "dirigete a la botella verde",
            CommandAction.FIND_VISUAL_TARGET,
            "green_bottle",
            object_approach_pose("green", "bottle")["x_m"],
            object_approach_pose("green", "bottle")["y_m"],
        ),
        (
            "inspecciona la caja azul",
            CommandAction.INSPECT,
            "blue_box",
            object_approach_pose("blue", "box")["x_m"],
            object_approach_pose("blue", "box")["y_m"],
        ),
        (
            "acercate al boton rojo",
            CommandAction.FIND_VISUAL_TARGET,
            "red_button",
            object_approach_pose("red", "button")["x_m"],
            object_approach_pose("red", "button")["y_m"],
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
        (
            "ve a la zona de inspeccion",
            CommandAction.GO_TO_POSE,
            station_pose("inspection_station")["x_m"],
            station_pose("inspection_station")["y_m"],
        ),
        (
            "llevame a la zona segura",
            CommandAction.GO_TO_POSE,
            station_pose("safe_zone")["x_m"],
            station_pose("safe_zone")["y_m"],
        ),
        (
            "ve a la zona de vertido",
            CommandAction.GO_TO_POSE,
            station_pose("hazard_dump")["x_m"],
            station_pose("hazard_dump")["y_m"],
        ),
        (
            "navega al laberinto",
            CommandAction.GO_TO_POSE,
            station_pose("obstacle_labyrinth")["x_m"],
            station_pose("obstacle_labyrinth")["y_m"],
        ),
        (
            "ve al punto 32",
            CommandAction.GO_TO_POSE,
            station_pose("checkpoint_32")["x_m"],
            station_pose("checkpoint_32")["y_m"],
        ),
        (
            "ve a la estacion de carga",
            CommandAction.GO_TO_CHARGING_STATION,
            station_pose("charging_station")["x_m"],
            station_pose("charging_station")["y_m"],
        ),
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
    assert command.parameters == station_pose("safe_zone")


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
