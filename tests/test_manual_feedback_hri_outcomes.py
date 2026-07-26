from __future__ import annotations

import pytest

from voice_gateway.response_planner import DialogueResponsePlanner


@pytest.mark.parametrize(
    ("reason", "expected"),
    (
        (
            "YOLO unavailable: simulation_catalog_fallback",
            ("camara", "posicion conocida"),
        ),
        (
            "deteccion 2D: informa, pero no autoriza coordenadas",
            ("veo el objeto", "posicion fiable"),
        ),
        (
            "object_present_but_unlocalized",
            ("veo el objeto", "posicion fiable"),
        ),
        (
            "push_corridor_blocked",
            ("espacio libre", "otra posicion"),
        ),
        (
            "push_no_space",
            ("espacio libre", "otra posicion"),
        ),
        (
            "navigation_no_progress",
            ("sin avance", "zona segura"),
        ),
        (
            "recovery_failed: no hay ruta libre a zona segura",
            ("ruta libre", "me quedo detenido"),
        ),
    ),
)
def test_blocked_outcomes_always_have_a_natural_spoken_response(
    reason: str,
    expected: tuple[str, str],
) -> None:
    response = DialogueResponsePlanner().for_blocked_reason(reason).lower()

    assert response.strip()
    assert all(fragment in response for fragment in expected)
    assert not any(
        jargon in response
        for jargon in ("yolo", "backend", "nav2", "runtime", "catalogo", "cmd_vel")
    )


def test_catalog_fallback_preserves_the_action_acknowledgement_without_jargon() -> None:
    response = DialogueResponsePlanner().for_perception_catalog_fallback(
        "De acuerdo. Me acerco a la pelota naranja."
    )

    assert response.startswith("De acuerdo. Me acerco a la pelota naranja.")
    assert "posicion conocida" in response
    assert "vuelva a mirar" in response
    assert "YOLO" not in response
    assert "backend" not in response
    assert "catalog" not in response.lower()


def test_no_progress_reports_an_already_started_home_recovery_truthfully() -> None:
    response = (
        DialogueResponsePlanner()
        .for_action_state(
            {
                "action": "navigate",
                "phase": "blocked",
                "reason": "return_home_started_after_no_progress",
            }
        )
        .lower()
    )

    assert "sin avance" in response
    assert "he detenido" in response
    assert "volviendo a la zona segura" in response
    assert "te avisare" in response
    assert "he llegado" not in response


def test_release_is_announced_only_after_a_confirmed_held_object_transition() -> None:
    planner = DialogueResponsePlanner()

    holding = planner.for_action_state(
        {
            "action": "gripper_open",
            "phase": "interacting",
            "held_object": "bottle_green_1",
        }
    )
    released = planner.for_action_state(
        {
            "action": "gripper_open",
            "phase": "completed",
            "held_object": None,
        }
    )
    plain_open = DialogueResponsePlanner().for_action_state(
        {
            "action": "gripper_open",
            "phase": "completed",
            "held_object": None,
        }
    )

    assert "posado la botella verde" not in holding.lower()
    assert "posado la botella verde" in released.lower()
    assert "posicion" in released.lower()
    assert "actualizada" in released.lower()
    assert "posado" not in plain_open.lower()


def test_stop_and_abort_home_remain_distinct_when_recovery_does_not_finish() -> None:
    planner = DialogueResponsePlanner()

    stop = planner.for_action_state({"action": "stop", "phase": "canceled"}).lower()
    abort = planner.for_action_state(
        {
            "action": "emergency_abort_to_safe_zone",
            "phase": "canceled",
            "message": "No hay ruta libre a zona segura.",
        }
    ).lower()

    assert "me he detenido" in stop
    assert "zona segura" not in stop
    assert "no he llegado" in abort
    assert "zona segura" in abort
    assert "me quedo detenido" in abort


@pytest.mark.parametrize("action", ("return_home", "emergency_abort_to_safe_zone"))
def test_failed_home_recovery_is_spoken_without_claiming_arrival(action: str) -> None:
    response = (
        DialogueResponsePlanner()
        .for_action_state(
            {
                "action": action,
                "phase": "failed",
                "message": "navigation_no_progress",
            }
        )
        .lower()
    )

    assert "no he encontrado una ruta libre" in response
    assert "zona segura" in response
    assert "me quedo detenido" in response
    assert "he llegado" not in response
    assert "backend" not in response
