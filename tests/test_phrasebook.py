"""Frases de voz del robot: variedad, determinismo, estilo y seguridad. Offline."""

from __future__ import annotations

from intent_parser import CommandAction
from task_manager import phrasebook

_FAMILIES = (
    phrasebook.LONG_RUNNING_CONFIRMATIONS,
    phrasebook.IMMEDIATE_CONFIRMATIONS,
    phrasebook.INTENT_ACKNOWLEDGEMENTS,
    phrasebook.NEXT_ACTION_OFFERS,
    phrasebook.BLOCKED_RESPONSES,
    phrasebook.COMPLETED_STATE_RESPONSES,
    phrasebook.GREETINGS,
    phrasebook.SYSTEM_READY,
    phrasebook.CAPABILITIES,
    phrasebook.INFO,
    phrasebook.SCAN_FIRST_PROMPTS,
    phrasebook.BLOCKED_ALTERNATIVES,
    phrasebook.COMPLETIONS,
    phrasebook.OBJECT_DISCOVERED,
    phrasebook.AMBIGUOUS,
    phrasebook.DID_NOT_UNDERSTAND,
    phrasebook.CONFIRM_REQUEST,
    phrasebook.ACKNOWLEDGEMENTS,
    phrasebook.CONFIRM_PROCEED,
    phrasebook.STAND_DOWN,
    phrasebook.FAREWELL,
)

_COMPLETION_TERMS = (
    "he llegado",
    "he avanzado",
    "he retrocedido",
    "completada",
    "estoy de vuelta",
    "ya he",
)


def test_stable_index_is_deterministic_and_bounded() -> None:
    for key in ("abre la pinza", "ve a la base", 0, 3, 17):
        idx = phrasebook.stable_index(key, 4)
        assert 0 <= idx < 4
        assert phrasebook.stable_index(key, 4) == idx  # determinista
    assert phrasebook.stable_index(5, 4) == 1  # int rota
    assert phrasebook.stable_index("x", 0) == 0  # n=0 seguro


def test_pick_is_stable_per_key_and_varies_across_keys() -> None:
    phrasings = ("a", "b", "c", "d")
    assert phrasebook.pick(phrasings, key="hola") == phrasebook.pick(
        phrasings, key="hola"
    )
    picks = {phrasebook.pick(phrasings, key=f"orden-{i}") for i in range(20)}
    assert len(picks) >= 2  # hay variedad
    assert phrasebook.pick((), key="x") == ""


def test_all_phrasings_are_plain_ascii() -> None:
    for family in _FAMILIES:
        for phrase in family:
            assert phrase.isascii(), phrase
            assert "\n" not in phrase


def test_families_are_non_empty_and_varied() -> None:
    for family in _FAMILIES:
        assert len(family) >= 3
        assert len(set(family)) == len(family)  # sin duplicados


def test_long_running_confirmations_never_claim_completion() -> None:
    for phrase in phrasebook.LONG_RUNNING_CONFIRMATIONS:
        lowered = phrase.lower()
        assert any(token in lowered for token in ("orden", "recibid", "marcha"))
        assert not any(term in lowered for term in _COMPLETION_TERMS), phrase


def test_execution_confirmation_preserves_style() -> None:
    # Accion larga: variantes confirman entrada, nunca finalizacion.
    canonical_long = "Orden recibida: navego al punto indicado."
    for i in range(12):
        msg = phrasebook.execution_confirmation(
            "go_to_pose", key=f"ve-{i}", canonical=canonical_long
        )
        assert msg in {canonical_long, *phrasebook.LONG_RUNNING_CONFIRMATIONS}
        assert not any(term in msg.lower() for term in _COMPLETION_TERMS)
    # Accion breve: tambien confirma despacho; action_state anuncia el final.
    canonical_imm = "Orden recibida: voy a abrir la pinza."
    seen = set()
    for i in range(12):
        msg = phrasebook.execution_confirmation(
            "gripper_open", key=f"abre-{i}", canonical=canonical_imm
        )
        assert msg in {canonical_imm, *phrasebook.IMMEDIATE_CONFIRMATIONS}
        assert not any(term in msg.lower() for term in _COMPLETION_TERMS)
        seen.add(msg)
    assert len(seen) >= 2  # varia


def test_execution_confirmation_without_canonical_uses_generics() -> None:
    msg = phrasebook.execution_confirmation("take_snapshot", key="foto")
    assert msg in phrasebook.IMMEDIATE_CONFIRMATIONS
    assert not any(term in msg.lower() for term in _COMPLETION_TERMS)


def test_humanize_entity_translates_public_labels_and_hides_internal_ids() -> None:
    assert phrasebook.humanize_entity("safe_zone") == "la zona segura"
    assert phrasebook.humanize_entity("aruco_23") == "el marcador 23"
    assert phrasebook.humanize_entity("waypoint-4") == "el punto 4"
    assert phrasebook.humanize_entity("operator_object_007") == "el objetivo indicado"
    assert phrasebook.humanize_entity("nav2/goal_frame") == "el objetivo indicado"


def test_action_state_response_describes_progress_and_next_action() -> None:
    state = {
        "action_id": "action-17",
        "action": "go_to_pose",
        "phase": "navigating",
        "goal_label": "safe_zone",
        "suggested_next_actions": ["report_status", "stop"],
    }

    response = phrasebook.action_state_response(state).lower()

    assert "zona segura" in response
    assert "avanzando" in response
    assert "estado" in response
    assert "go_to_pose" not in response
    assert "action-17" not in response
    assert "complet" not in response


def test_action_state_response_only_claims_completion_when_completed() -> None:
    non_completed_phases = (
        "accepted",
        "dispatching",
        "observing",
        "navigating",
        "dwell",
        "preempting",
        "interacting",
        "reaching",
        "pushing",
        "pressing",
        "releasing_button",
        "closing_gripper",
        "lifting",
        "holding",
        "lowering",
        "opening_gripper",
        "retracting",
        "awaiting_choice",
        "failed",
        "blocked",
        "canceled",
        "emergency_stopped",
        "idle",
        "unexpected_phase",
    )
    completion_claims = (
        "he completado",
        "he terminado",
        "ya he acabado",
    )

    for phase in non_completed_phases:
        response = phrasebook.action_state_response(
            {
                "action_id": f"action-{phase}",
                "action": "go_to_pose",
                "phase": phase,
                "goal_label": "safe_zone",
            }
        ).lower()
        assert not any(claim in response for claim in completion_claims), response

    completed = phrasebook.action_state_response(
        {
            "action_id": "action-completed",
            "action": "go_to_pose",
            "phase": "completed",
            "goal_label": "safe_zone",
        }
    ).lower()
    assert any(claim in completed for claim in completion_claims)
    assert "zona segura" in completed


def test_action_state_response_is_stable_but_varies_by_context() -> None:
    state = {
        "action_id": "action-stable",
        "action": "take_snapshot",
        "phase": "accepted",
    }
    assert phrasebook.action_state_response(state) == phrasebook.action_state_response(
        state
    )

    responses = {
        phrasebook.action_state_response({**state, "action_id": f"action-{index}"})
        for index in range(20)
    }
    assert len(responses) >= 2
    for response in responses:
        assert all(
            not sentence or sentence[0].isupper()
            for sentence in (part.strip() for part in response.split(".")[:-1])
        )


def test_long_running_actions_are_real_command_actions() -> None:
    # Anti-drift: cada accion marcada como larga existe en el enum real. (Debe
    # reflejar LONG_RUNNING_RUNTIME_ACTIONS del gateway; ver nota de coordinacion.)
    real = {action.value for action in CommandAction}
    assert phrasebook.LONG_RUNNING_CONFIRMATION_ACTIONS <= real
    assert {"push_object", "grasp_object", "press_button"} <= (
        phrasebook.LONG_RUNNING_CONFIRMATION_ACTIONS
    )


def test_templates_fill_placeholders() -> None:
    discovered = phrasebook.object_discovered(
        "una pelota naranja", "a tu izquierda", key="obj-1"
    )
    assert "una pelota naranja" in discovered
    assert "a tu izquierda" in discovered
    assert "{" not in discovered and "}" not in discovered
    clarif = phrasebook.ambiguous("la verde o la azul", key="amb-1")
    assert "la verde o la azul" in clarif
    assert "{" not in clarif and "}" not in clarif


def test_conversational_helpers_return_from_their_family() -> None:
    assert phrasebook.greeting(key="k") in phrasebook.GREETINGS
    assert phrasebook.system_ready(key="k") in phrasebook.SYSTEM_READY
    assert phrasebook.capabilities(key="k") in phrasebook.CAPABILITIES
    assert phrasebook.info(key="k") in phrasebook.INFO
    assert phrasebook.scan_first_prompt(key="k") in phrasebook.SCAN_FIRST_PROMPTS
    assert phrasebook.blocked_alternative(key="k") in phrasebook.BLOCKED_ALTERNATIVES
    assert phrasebook.completion(key="k") in phrasebook.COMPLETIONS
    assert phrasebook.did_not_understand(key="k") in phrasebook.DID_NOT_UNDERSTAND
    assert phrasebook.acknowledge(key="k") in phrasebook.ACKNOWLEDGEMENTS
    assert phrasebook.confirm_proceed(key="k") in phrasebook.CONFIRM_PROCEED
    assert phrasebook.stand_down(key="k") in phrasebook.STAND_DOWN
    assert phrasebook.farewell(key="k") in phrasebook.FAREWELL


def test_confirm_request_fills_action_description() -> None:
    msg = phrasebook.confirm_request("saque una foto", key="c1")
    assert "saque una foto" in msg
    assert "{action}" not in msg
    assert "{" not in msg and "}" not in msg


def test_object_offer_covers_sim_classes_and_is_safe_for_person() -> None:
    for object_class in (
        "ball",
        "bottle",
        "box",
        "button",
        "cone",
        "backpack",
        "chair",
        "cup",
        "person",
    ):
        offer = phrasebook.object_offer(object_class, key="o1")
        assert offer in phrasebook.OBJECT_OFFERS[object_class]
    # La persona nunca se empuja/coge y se respeta el consentimiento.
    person_offer = phrasebook.object_offer("person", key="o2").lower()
    assert "permiso" in person_offer or "consentimiento" in person_offer
    # Clase desconocida -> oferta generica segura.
    assert phrasebook.object_offer("dragon", key="o3") in phrasebook._DEFAULT_OFFER
    # Cada familia de oferta: ASCII, sin duplicados, varias variantes.
    for family in (*phrasebook.OBJECT_OFFERS.values(), phrasebook._DEFAULT_OFFER):
        assert len(family) >= 2 and len(set(family)) == len(family)
        for phrase in family:
            assert phrase.isascii()
