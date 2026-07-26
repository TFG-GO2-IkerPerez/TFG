from __future__ import annotations

import json
from pathlib import Path

from voice_gateway.dialogue_manager import DialogueManager
from voice_gateway.perceived_objects import human_object_label


REPO_ROOT = Path(__file__).resolve().parents[1]
GRAPH = json.loads(
    (REPO_ROOT / "config/hri/proactive_assistant_graph.json").read_text(
        encoding="utf-8"
    )
)


def _detection(
    object_id: str,
    object_class: str,
    color: str,
    *,
    distance_m: float,
) -> dict[str, object]:
    return {
        "object_id": object_id,
        "object_class": object_class,
        "color": color,
        "confidence": 0.94,
        "validated": True,
        "semantic_validated": True,
        "localized": True,
        "motion_target_ready": True,
        "observed_in_current_frame": True,
        "distance_m": distance_m,
        "bearing_deg": 8.0,
        "approach_goal": {"x_m": 0.6, "y_m": 0.1, "yaw_deg": 4.0},
    }


def _manager(
    detections: list[dict[str, object]],
    *,
    runtime: dict[str, object] | None = None,
) -> DialogueManager:
    inventory = {
        "available": True,
        "semantic_available": True,
        "detections": detections,
    }
    return DialogueManager(
        GRAPH,
        perception_inventory_provider=lambda: inventory,
        runtime_state_provider=lambda: runtime or {},
    )


def test_status_and_inventory_narrate_live_facts_without_technical_ids() -> None:
    manager = _manager(
        [
            _detection(
                "discovery_backpack_1",
                "backpack",
                "blue",
                distance_m=1.2,
            ),
            _detection("ball_orange_2", "ball", "orange", distance_m=2.1),
        ],
        runtime={
            "available": True,
            "phase": "executing",
            "action": "explore_environment",
        },
    )

    status = manager.process_turn("robot, estado", session_id="manual-status")
    inventory = manager.process_turn(
        "dime que objetos ves", session_id="manual-inventory"
    )

    assert "explorando el entorno" in status.spoken_response.lower()
    assert "mochila azul" in status.spoken_response.lower()
    assert "estado" not in status.spoken_response.lower()
    assert "mochila azul" in inventory.spoken_response.lower()
    assert "pelota naranja" in inventory.spoken_response.lower()
    assert "discovery_backpack_1" not in inventory.spoken_response


def test_missing_object_always_has_spoken_reason_and_next_step() -> None:
    turn = _manager([]).process_turn(
        "pulsa el boton rojo",
        session_id="manual-missing",
    )

    assert turn.blocked is True
    assert turn.candidate_command_text is None
    assert "no veo el boton rojo" in turn.spoken_response.lower()
    assert "mirar alrededor" in turn.spoken_response.lower()


def test_photo_and_inspection_keep_target_and_are_not_the_same_command() -> None:
    bottle = _detection(
        "bottle_green_1",
        "bottle",
        "green",
        distance_m=1.4,
    )
    manager = _manager([bottle])

    photo = manager.process_turn(
        "haz una foto de la botella verde",
        session_id="manual-photo",
    )
    inspect = manager.process_turn(
        "inspecciona la botella verde",
        session_id="manual-inspect",
    )

    assert photo.candidate_command_text == "robot, saca una foto de la botella verde"
    assert inspect.candidate_command_text == "robot, inspecciona la botella verde"
    assert photo.candidate_command_text != inspect.candidate_command_text
    assert "acercare" in photo.spoken_response.lower()
    assert "observare de frente" in inspect.spoken_response.lower()


def test_short_other_reference_selects_the_remaining_visible_instance() -> None:
    manager = _manager(
        [
            _detection("ball_orange_1", "ball", "orange", distance_m=1.0),
            _detection("ball_blue_1", "ball", "blue", distance_m=1.8),
        ]
    )
    first = manager.process_turn(
        "acercate a la pelota naranja",
        session_id="manual-reference",
    )
    other = manager.process_turn(
        "no, la otra",
        session_id="manual-reference",
    )

    assert first.object_id == "ball_orange_1"
    assert other.object_id == "ball_blue_1"
    assert "pelota azul" in str(other.candidate_command_text)


def test_stop_and_abort_to_safe_zone_have_distinct_natural_responses() -> None:
    manager = _manager([])

    stop = manager.process_turn("robot para", session_id="manual-stop")
    abort = manager.process_turn(
        "cancela y vuelve a la zona segura",
        session_id="manual-abort",
    )

    assert "parada" in stop.spoken_response.lower()
    assert "cancelado la tarea de detenerme" not in stop.spoken_response.lower()
    assert "regreso a la zona segura" in abort.spoken_response.lower()
    assert abort.candidate_command_text == "robot, parada segura"


def test_turn_without_direction_asks_a_spoken_clarification() -> None:
    turn = _manager([]).process_turn(
        "gira 90 grados",
        session_id="manual-turn-direction",
    )

    assert turn.graph_node == "clarifying_task"
    assert turn.reason == "missing_turn_direction"
    assert turn.candidate_command_text is None
    assert "izquierda o derecha" in turn.spoken_response.lower()


def test_known_destinations_do_not_require_visual_inventory_entries() -> None:
    manager = _manager([])

    safe_zone = manager.process_turn(
        "ve a la zona segura",
        session_id="manual-safe-zone",
    )
    inspection = manager.process_turn(
        "ve a la zona de inspeccion",
        session_id="manual-inspection-zone",
    )

    assert safe_zone.candidate_command_text == "robot, ve a la zona segura"
    assert "zona segura" in safe_zone.spoken_response.lower()
    assert inspection.candidate_command_text == "robot, ve a la zona de inspeccion"
    assert "no veo" not in inspection.spoken_response.lower()


def test_guided_continue_and_cancel_require_and_preserve_runtime_context() -> None:
    manager = _manager([])

    contextless = manager.process_turn(
        "siguiente",
        session_id="manual-guided-none",
    )
    assert contextless.candidate_command_text is None
    assert "no hay una tarea en pausa" in contextless.spoken_response.lower()

    manager.sync_runtime_state(
        "manual-guided-active",
        {
            "available": True,
            "action": "guided_demo_route",
            "phase": "awaiting_choice",
            "extra": {
                "guided_route_active": True,
                "guided_route_id": "objects",
                "guided_route_index": 0,
                "guided_route_total": 3,
            },
        },
    )
    continued = manager.process_turn(
        "siguiente",
        session_id="manual-guided-active",
    )
    canceled = manager.process_turn(
        "cancela la demostracion",
        session_id="manual-guided-active",
        runtime_action_active=True,
    )

    assert continued.candidate_action == "continue_guided_route"
    assert continued.candidate_command_text is not None
    assert canceled.runtime_cancel_requested is True
    assert canceled.candidate_command_text == "robot para"
    assert "detener la tarea actual" in canceled.spoken_response.lower()


def test_explicit_scan_moves_but_inventory_questions_only_report() -> None:
    manager = _manager([_detection("ball_orange_1", "ball", "orange", distance_m=1.0)])

    scan = manager.process_turn("escanea el laboratorio", session_id="manual-scan")
    report = manager.process_turn(
        "mira alrededor",
        session_id="manual-report",
    )

    assert scan.candidate_action == "explore_environment"
    assert scan.candidate_command_text == "robot, explora el laboratorio"
    assert report.candidate_command_text is None
    assert "pelota naranja" in report.spoken_response.lower()


def test_what_are_you_doing_narrates_the_live_action() -> None:
    turn = _manager(
        [],
        runtime={
            "available": True,
            "phase": "executing",
            "action": "take_snapshot",
        },
    ).process_turn(
        "que estas haciendo",
        session_id="manual-live-action",
    )

    assert "encuadrando la fotografia" in turn.spoken_response.lower()
    assert "estado" not in turn.spoken_response.lower()


def test_public_label_removes_catalog_prefixes_and_ids() -> None:
    assert (
        human_object_label(
            {
                "object_id": "discovery_backpack_17",
                "label": "discovery_backpack",
            }
        )
        == "mochila"
    )
    assert (
        human_object_label(
            {
                "object_id": "simulation_ball_orange_4",
                "label": "simulation_ball_orange_4",
            }
        )
        == "pelota naranja"
    )
