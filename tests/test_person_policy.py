"""Politica de persona: APROXIMACION a distancia de seguridad SI, CONTACTO NO.

El robot puede observar y aproximarse a una persona, deteniendose a una distancia
social (standoff mayor que para objetos), pero NUNCA empujarla, agarrarla ni pulsar
sobre ella. Se verifica en las capas que importan:

1. Parser cerrado: "ve a la persona" produce una aproximacion (FIND_VISUAL_TARGET),
   no se bloquea.
2. SafetySupervisor (gate de ejecucion): permite aproximarse/observar a una persona
   pero BLOQUEA fail-closed el contacto (push/grasp/press), en SIMULATION y
   HARDWARE, sin que la simulacion permisiva lo relaje.
3. Contrato de percepcion: la persona tiene affordance "approach" (no push/grasp) y
   un standoff de aproximacion mayor que el de un objeto.
4. Resolver de inventario: una persona SI se resuelve como objetivo de aproximacion.

Offline, sin ROS ni red.
"""

from __future__ import annotations

import pytest

from intent_parser import (
    CommandAction,
    CommandTarget,
    HighLevelCommand,
    RuleIntentParser,
)
from perception_bridge.contracts import (
    DEFAULT_STAND_OFF_M,
    affordances_for_class,
    stand_off_for_class,
)
from safety_supervisor import SafetySupervisor
from voice_gateway.perceived_objects import resolve_perceived_object

PERSON_APPROACH_PHRASES = (
    "robot, ve a la persona",
    "robot, acercate a la persona azul",
    "ve hacia el humano",
    "aproximate al usuario",
)

PERSON_CONTACT_ACTIONS = (
    CommandAction.PUSH_OBJECT,
    CommandAction.GRASP_OBJECT,
    CommandAction.PRESS_BUTTON,
)

PERSON_APPROACH_ACTIONS = (
    CommandAction.FIND_VISUAL_TARGET,
    CommandAction.GO_TO_POSE,
    CommandAction.INSPECT,
)


@pytest.mark.parametrize("text", PERSON_APPROACH_PHRASES)
def test_parser_allows_approaching_a_person(text: str) -> None:
    parsed = RuleIntentParser().parse(text)
    # Aproximarse a una persona es una busqueda/aproximacion visual legitima.
    assert parsed.action == CommandAction.FIND_VISUAL_TARGET, (text, parsed.action)
    assert parsed.parameters.get("object_class") == "person", text
    assert "x_m" in parsed.parameters and "y_m" in parsed.parameters, text


def _person_command(action: CommandAction) -> HighLevelCommand:
    return HighLevelCommand(
        raw_text="x",
        normalized_text="x",
        action=action,
        target=CommandTarget.TASK,
        parameters={
            "object_class": "person",
            "target_name": "blue_person",
            "x_m": 1.55,
            "y_m": 0.95,
            "yaw_deg": 90.0,
        },
    )


@pytest.mark.parametrize("action", PERSON_CONTACT_ACTIONS)
def test_supervisor_blocks_contact_with_a_person(action: CommandAction) -> None:
    decision = SafetySupervisor(target_mode="SIMULATION").evaluate(
        _person_command(action)
    )
    assert decision.allowed is False, action
    assert decision.safety_level == "blocked", action


@pytest.mark.parametrize("action", PERSON_APPROACH_ACTIONS)
def test_supervisor_allows_observing_or_approaching_a_person(
    action: CommandAction,
) -> None:
    decision = SafetySupervisor(target_mode="SIMULATION").evaluate(
        _person_command(action)
    )
    assert decision.allowed is True, action


def test_supervisor_person_contact_block_holds_on_hardware_and_permissive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert (
        SafetySupervisor(target_mode="HARDWARE_MICRO_LAB")
        .evaluate(_person_command(CommandAction.GRASP_OBJECT))
        .allowed
        is False
    )
    monkeypatch.setenv("TFG_SIM_PERMISSIVE", "1")
    relaxed = SafetySupervisor(target_mode="SIMULATION").evaluate(
        _person_command(CommandAction.PUSH_OBJECT)
    )
    assert relaxed.allowed is False  # un bloqueo de contacto no se relaja


def test_person_has_approach_affordance_but_no_contact() -> None:
    affordances = affordances_for_class("person")
    assert "approach" in affordances
    assert "conversation" in affordances
    assert not any(
        contact in affordances
        for contact in ("push_object", "grasp_object", "press_button")
    )


def test_person_standoff_is_larger_than_for_objects() -> None:
    # La persona se aproxima a distancia social; un objeto, mas cerca.
    assert stand_off_for_class("person") > stand_off_for_class("ball")
    assert stand_off_for_class("ball") == DEFAULT_STAND_OFF_M


def test_perceived_resolver_can_resolve_a_person_for_approach() -> None:
    inventory = {
        "available": True,
        "detections": [
            {
                "object_id": "person_blue_1",
                "label": "Persona azul",
                "object_class": "person",
                "color": "blue",
                "validated": True,
                "approach_goal": {"x_m": 1.0, "y_m": 2.0, "yaw_deg": 0.0},
            }
        ],
    }
    resolution = resolve_perceived_object(
        inventory, text="acercate a la persona azul", object_class="person"
    )
    # Ya NO se bloquea: la persona es un objetivo de aproximacion valido.
    assert resolution.status != "blocked_person"
    assert resolution.selected is not None
    assert resolution.selected["object_id"] == "person_blue_1"
