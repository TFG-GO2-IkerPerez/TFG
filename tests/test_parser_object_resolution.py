"""Tests offline: el parser resuelve objetos del mundo a sus coords REALES y
entiende mas formas de pedir aproximarse/empujar (sinonimos -> misma accion)."""

from __future__ import annotations

from intent_parser import CommandAction, RuleIntentParser
from intent_parser.reference_catalog import object_approach_pose


def _p(text: str):
    return RuleIntentParser().parse(text)


def test_push_orange_ball_routes_to_real_object() -> None:
    c = _p("empuja la pelota naranja")
    assert c.action == CommandAction.PUSH_OBJECT
    assert c.parameters["target_name"] == "ball_orange"
    assert c.parameters["object_class"] == "ball"
    assert c.parameters["distance_m"] == 0.18


def test_approach_orange_ball_goes_to_real_coords() -> None:
    c = _p("acercate a la pelota naranja")
    expected = object_approach_pose("orange", "ball")
    assert c.action == CommandAction.FIND_VISUAL_TARGET
    assert c.parameters["target_name"] == "orange_ball"
    assert c.parameters["x_m"] == expected["x_m"]
    assert c.parameters["y_m"] == expected["y_m"]


def test_approach_synonyms_all_reach_visual_target() -> None:
    phrases = (
        "aproximate a la pelota naranja",
        "ve hacia la pelota naranja",
        "dirigete a la pelota naranja",
        "muevete hacia la pelota naranja",
        "anda hacia la pelota naranja",
        "podrias acercarte un poco a la pelota naranja",
        "ponte cerca de la pelota naranja",
        "ve junto a la pelota naranja",
        "ponte al lado de la botella verde",
    )
    for phrase in phrases:
        c = _p(phrase)
        assert c.action == CommandAction.FIND_VISUAL_TARGET, phrase
        if "botella" in phrase:
            assert c.parameters["target_name"] == "green_bottle", phrase
        else:
            assert c.parameters["target_name"] == "orange_ball", phrase


def test_known_objects_use_real_world_coords() -> None:
    bottle = _p("ve a la botella verde")
    bottle_pose = object_approach_pose("green", "bottle")
    assert bottle.parameters["target_name"] == "green_bottle"
    assert bottle.parameters["x_m"] == bottle_pose["x_m"]
    assert bottle.parameters["y_m"] == bottle_pose["y_m"]

    box = _p("inspecciona la caja azul")
    box_pose = object_approach_pose("blue", "box")
    assert box.parameters["target_name"] == "blue_box"
    assert box.parameters["x_m"] == box_pose["x_m"]
    assert box.parameters["y_m"] == box_pose["y_m"]

    button = _p("acercate al boton rojo")
    button_pose = object_approach_pose("red", "button")
    assert button.parameters["target_name"] == "red_button"
    assert button.parameters["x_m"] == button_pose["x_m"]
    assert button.parameters["y_m"] == button_pose["y_m"]


def test_unknown_object_keeps_generic_search_pose() -> None:
    c = _p("busca el punto amarillo")
    assert c.action == CommandAction.FIND_VISUAL_TARGET
    assert c.parameters["x_m"] == 1.55 and c.parameters["y_m"] == 0.95


def test_object_without_color_resolves_to_its_only_catalog_instance() -> None:
    # "la botella"/"la pelota"/"la caja" (sin color) -> su unico objeto del catalogo,
    # a las MISMAS coords reales que la version con color (no al centro generico).
    bottle = _p("ve a la botella")
    bottle_pose = object_approach_pose("green", "bottle")
    assert bottle.action == CommandAction.FIND_VISUAL_TARGET
    assert bottle.parameters["x_m"] == bottle_pose["x_m"]
    assert bottle.parameters["y_m"] == bottle_pose["y_m"]

    ball = _p("acercate a la pelota")
    ball_pose = object_approach_pose("orange", "ball")
    assert ball.parameters["x_m"] == ball_pose["x_m"]
    assert ball.parameters["y_m"] == ball_pose["y_m"]

    box = _p("inspecciona la caja")
    box_pose = object_approach_pose("blue", "box")
    assert box.parameters["x_m"] == box_pose["x_m"]
    assert box.parameters["y_m"] == box_pose["y_m"]
