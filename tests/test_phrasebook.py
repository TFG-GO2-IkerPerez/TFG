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
            assert "Como siguiente paso" not in phrase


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
    assert "preguntarme como va la tarea" in response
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


def test_completed_status_and_inspect_narrate_confirmed_runtime_results() -> None:
    status_message = "NAV2 status=2 goal_frame=map"
    public_status = (
        "Posicion confirmada: x 1.25, y menos 0.5. Recorrido activo: exploracion."
    )
    status = phrasebook.action_state_response(
        {
            "action_id": "status-confirmed",
            "action": "report_status",
            "phase": "completed",
            "message": status_message,
            "public_message": public_status,
        }
    ).lower()
    inspection = phrasebook.action_state_response(
        {
            "action_id": "inspect-confirmed",
            "action": "inspect",
            "phase": "completed",
            "message": "Inspeccion completada sobre la botella verde.",
        }
    ).lower()

    assert public_status.lower() in status
    assert status_message.lower() not in status
    assert "estado" not in status
    assert "inspeccion completada sobre la botella verde" in inspection
    assert "runtime preparado" not in inspection


def test_completed_results_distinguish_photo_inspection_and_approach() -> None:
    photo = phrasebook.action_state_response(
        {"action": "take_snapshot", "phase": "completed"}
    ).lower()
    inspection = phrasebook.action_state_response(
        {"action": "inspect", "phase": "completed"}
    ).lower()
    approach = phrasebook.action_state_response(
        {
            "action": "approach_marker",
            "phase": "completed",
            "goal_label": "aruco_23",
        }
    ).lower()

    assert "foto esta lista" in photo
    assert "inspeccion" in inspection
    assert "acercarme" in approach
    assert "foto esta lista" not in inspection
    assert "inspeccion" not in approach


def test_failed_action_uses_confirmed_public_cause_and_a_concrete_recovery() -> None:
    response = phrasebook.action_state_response(
        {
            "action": "take_snapshot",
            "phase": "failed",
            "message": "camera_driver status=timeout",
            "public_message": "La camara no ha entregado una imagen.",
        }
    ).lower()

    assert "la camara no ha entregado una imagen" in response
    assert "repita la foto" in response
    assert "camera_driver" not in response
    assert "complet" not in response


def test_non_completed_state_never_repeats_a_completion_claim_from_payload() -> None:
    for phase in ("accepted", "navigating", "failed", "blocked", "canceled"):
        response = phrasebook.action_state_response(
            {
                "action": "approach_marker",
                "phase": phase,
                "public_message": (
                    "Inspeccion completada: he llegado al marcador y he terminado."
                ),
            }
        ).lower()

        assert "completad" not in response
        assert "he llegado" not in response
        assert "he terminado" not in response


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


def test_stop_and_abort_to_safe_have_distinct_truthful_terminal_narration() -> None:
    stopped = phrasebook.action_state_response(
        {
            "action": "stop",
            "phase": "canceled",
            "public_message": "Me he detenido y la tarea queda cancelada.",
        }
    ).lower()
    stop = phrasebook.action_state_response(
        {"action": "stop", "phase": "failed"}
    ).lower()
    abort = phrasebook.action_state_response(
        {"action": "emergency_abort_to_safe_zone", "phase": "failed"}
    ).lower()

    assert "me he detenido" in stopped
    assert "solicitud de parada se ha cancelado" not in stopped
    assert "parada" in stop
    assert "zona segura" not in stop
    assert "zona segura" in abort
    assert "llegado" in abort
    assert "complet" not in stop
    assert "complet" not in abort


def test_exploration_and_guided_route_narrate_progress_without_early_success() -> None:
    exploration = phrasebook.action_state_response(
        {"action": "explore_environment", "phase": "navigating"}
    ).lower()
    guided = phrasebook.action_state_response(
        {"action": "guided_demo_route", "phase": "navigating"}
    ).lower()
    paused = phrasebook.action_state_response(
        {"action": "guided_demo_route", "phase": "awaiting_choice"}
    ).lower()
    completed = phrasebook.action_state_response(
        {"action": "guided_demo_route", "phase": "completed"}
    ).lower()

    assert "recorriendo el entorno" in exploration
    assert "siguiente tramo" in guided
    assert "en pausa" in paused
    assert "siguiente" in paused
    assert "cancela la demostracion" in paused
    assert "ha terminado" in completed
    for response in (exploration, guided, paused):
        assert "ha terminado" not in response
        assert "he completado" not in response


def test_public_inventory_and_capability_phrasing_is_factual_and_distinct() -> None:
    inventory = phrasebook.object_discovered(
        "una botella verde", "a la izquierda", key=3
    ).lower()

    assert "una botella verde" in inventory
    assert "a la izquierda" in inventory
    assert "foto" in inventory
    assert "inspeccion" in inventory
    assert "movimiento" in inventory

    for index in range(len(phrasebook.CAPABILITIES)):
        capability = phrasebook.capabilities(key=index).lower()
        assert "estado" not in capability
        assert "como siguiente paso" not in capability
        if any(token in capability for token in ("movimiento", "moverme", "brazo")):
            assert any(
                guard in capability
                for guard in ("depende", "antes", "si el movimiento")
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
