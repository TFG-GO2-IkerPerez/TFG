"""Compact cross-layer regression derived from the manual simulation audit.

The audit found failures that only appear when the scenario catalog, dialogue,
semantic recovery and simulator contracts disagree.  This file deliberately uses
pure APIs and doubles: it is a fast guardrail, not a Gazebo or cloud smoke.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from intent_parser import CommandAction, RuleIntentParser
from intent_parser.reference_catalog import (
    REFERENCE_OBJECT_APPROACH_POSES,
    REFERENCE_STATION_POSES,
)
from mock_hw.environment_discovery import build_detection_inventory
from mock_hw.sim_catalog import INTERACTABLE_OBJECTS, STATIONS, scenario_visual_catalog
from voice_gateway.app import _real_arm_enabled
from voice_gateway.dialogue_manager import DialogueManager
from voice_gateway.perception_events import normalize_inventory
from voice_gateway.semantic_interpreter import (
    LocalSemanticInterpreterError,
    SemanticInterpreter,
    normalize_contextual_asr_text,
)


ROOT = Path(__file__).resolve().parents[1]
GRAPH = json.loads(
    (ROOT / "config/hri/proactive_assistant_graph.json").read_text(encoding="utf-8")
)
SCHEMA = json.loads(
    (ROOT / "config/hri/semantic_interpreter_candidate.schema.json").read_text(
        encoding="utf-8"
    )
)

# This is the compact promise table extracted from the three manual protocols.
# It is intentionally independent from SCENARIOS so a catalog regression is
# visible instead of being silently accepted by the test.
MANUAL_SCENARIO_MATRIX = {
    "lab_basic": {
        "stations": {"safe_zone", "inspection_station", "checkpoint_32"},
        "objects": {"ball_orange", "bottle_green"},
    },
    "lab_semantic": {
        "stations": {
            "safe_zone",
            "inspection_station",
            "pickup_station",
            "charging_station",
            "hazard_dump",
            "obstacle_labyrinth",
            "checkpoint_32",
            "yellow_target",
        },
        "objects": {"ball_orange", "bottle_green", "box_blue", "button_red"},
    },
    "lab_obstacles": {
        "stations": {"safe_zone", "obstacle_labyrinth", "checkpoint_32"},
        "objects": {"box_blue"},
    },
    "lab_interaction": {
        "stations": {
            "safe_zone",
            "inspection_station",
            "pickup_station",
            "yellow_target",
        },
        "objects": {"ball_orange", "bottle_green", "box_blue", "button_red"},
    },
    "lab_discovery": {
        "stations": {"safe_zone", "checkpoint_32", "yellow_target"},
        # Discovery deliberately publishes seeded runtime IDs (for example
        # discovery_bottle_green_1), so its stable promise is class coverage.
        "objects": set(),
        "classes": {"ball", "bottle", "box", "button"},
    },
    "lab_office": {
        "stations": {
            "safe_zone",
            "inspection_station",
            "pickup_station",
            "charging_station",
            "checkpoint_32",
            "yellow_target",
        },
        "objects": {"ball_orange", "bottle_green", "box_blue", "button_red"},
    },
    "lab_stress": {
        # Stress validates route recovery in a deliberately constrained map.
        # The complete object/action graph remains covered by semantic, office
        # and interaction; absent targets here must be explained, never faked.
        "stations": {"safe_zone", "obstacle_labyrinth", "checkpoint_32"},
        "objects": {"box_blue"},
    },
}

STATION_PHRASES = {
    "safe_zone": "ve a la zona segura",
    "inspection_station": "ve a la zona de inspeccion",
    "pickup_station": "ve al punto de recogida",
    "charging_station": "ve a la estacion de carga",
    "hazard_dump": "ve a la zona de vertido",
    "obstacle_labyrinth": "ve al laberinto",
    "checkpoint_32": "ve al punto 32",
    "yellow_target": "ve al objetivo amarillo",
}


def test_parser_and_simulation_share_one_reference_geometry() -> None:
    parser = RuleIntentParser()

    for station_name, expected in REFERENCE_STATION_POSES.items():
        station = STATIONS[station_name]
        actual = (station["x_m"], station["y_m"], station["yaw_deg"])
        assert actual == expected, station_name

        command = parser.parse(STATION_PHRASES[station_name])
        parsed = tuple(command.parameters[key] for key in ("x_m", "y_m", "yaw_deg"))
        assert parsed == expected, station_name

    object_keys = {
        ("green", "bottle"): "bottle_green",
        ("orange", "ball"): "ball_orange",
        ("blue", "box"): "box_blue",
        ("red", "button"): "button_red",
    }
    for reference_key, object_key in object_keys.items():
        goal = INTERACTABLE_OBJECTS[object_key]["approach_goal"]
        actual = (goal["x_m"], goal["y_m"], goal["yaw_deg"])
        assert actual == REFERENCE_OBJECT_APPROACH_POSES[reference_key], object_key

    # Estos dos objetivos son exclusivamente placas de suelo atravesables.
    assert "fixture" not in STATIONS["checkpoint_32"]
    assert "fixture" not in STATIONS["yellow_target"]


def _dialogue_inventory(
    interactables: dict[str, dict[str, object]]
) -> dict[str, object]:
    detections = []
    for detection in build_detection_inventory(interactables, max_range_m=100.0):
        item = detection.to_dict()
        item.update(
            {
                "validated": True,
                "semantic_validated": True,
                "localized": True,
                "motion_target_ready": detection.approach_goal is not None,
                "observed_in_current_frame": True,
            }
        )
        detections.append(item)
    return {"available": True, "semantic_available": True, "detections": detections}


def _manager(
    inventory: dict[str, object], *, runtime: dict[str, object] | None = None
) -> DialogueManager:
    return DialogueManager(
        GRAPH,
        perception_inventory_provider=lambda: inventory,
        runtime_state_provider=lambda: runtime or {},
    )


def _semantic_context() -> dict[str, object]:
    return {
        "inventory": {
            "available": True,
            "objects": [
                {
                    "object_id": "ball_orange_1",
                    "class": "ball",
                    "color": "orange",
                    "affordances": ["approach", "take_snapshot", "push"],
                    "motion_target_ready": True,
                },
                {
                    "object_id": "bottle_green_1",
                    "class": "bottle",
                    "color": "green",
                    "affordances": ["approach", "inspect", "take_snapshot"],
                    "motion_target_ready": True,
                },
            ],
        }
    }


def test_manual_scenario_promises_remain_resolvable_across_catalog_and_parser() -> None:
    parser = RuleIntentParser()

    for scenario, expected in MANUAL_SCENARIO_MATRIX.items():
        _definition, stations, interactables, _obstacles = scenario_visual_catalog(
            scenario
        )
        assert expected["stations"] <= set(stations), scenario
        assert expected["objects"] <= set(interactables), scenario
        expected_classes = set(expected.get("classes", set()))
        assert expected_classes <= {
            str(item.get("object_class") or "") for item in interactables.values()
        }, scenario

        for station_key in expected["stations"]:
            command = parser.parse(STATION_PHRASES[station_key])
            assert command.action is not CommandAction.UNKNOWN, (scenario, station_key)

        inventory = _dialogue_inventory(interactables)
        visible_ids = {item["object_id"] for item in inventory["detections"]}
        assert expected["objects"] <= visible_ids, scenario
        assert expected_classes <= {
            str(item["object_class"] or "") for item in inventory["detections"]
        }, scenario


@pytest.mark.parametrize(
    "phrase",
    (
        "pulsa el boton rojo",
        "coge la botella verde",
        "empuja la pelota naranja",
    ),
)
def test_absent_simulation_action_always_returns_a_spoken_clarification(
    phrase: str,
) -> None:
    turn = _manager(
        {"available": True, "semantic_available": True, "detections": []}
    ).process_turn(phrase, session_id=f"missing-{phrase}")

    assert turn.blocked is True
    assert turn.execution_ready is False
    assert turn.spoken_response.strip()
    assert "no veo" in turn.spoken_response.lower()
    assert turn.suggested_replies


def test_stop_abort_status_and_home_are_distinct_user_contracts() -> None:
    runtime = {
        "available": True,
        "phase": "executing",
        "action": "explore_environment",
    }
    manager = _manager(
        {"available": True, "semantic_available": True, "detections": []},
        runtime=runtime,
    )

    turns = {
        "stop": manager.process_turn("robot para", session_id="priority-stop"),
        "abort": manager.process_turn(
            "aborta a zona segura", session_id="priority-abort"
        ),
        "status": manager.process_turn("robot, estado", session_id="priority-status"),
        "home": manager.process_turn("vuelve a casa", session_id="priority-home"),
    }

    assert turns["stop"].command["action"] is CommandAction.STOP
    assert (
        turns["abort"].command["action"] is CommandAction.EMERGENCY_ABORT_TO_SAFE_ZONE
    )
    assert turns["home"].command["action"] is CommandAction.RETURN_HOME
    assert turns["status"].candidate_action == "report_status"
    assert "explorando el entorno" in turns["status"].spoken_response.lower()
    assert (
        "cancelado la tarea de detenerme" not in turns["stop"].spoken_response.lower()
    )
    assert "zona segura" in turns["abort"].spoken_response.lower()
    assert (
        len(
            {
                turns["stop"].candidate_action,
                turns["abort"].candidate_action,
                turns["status"].candidate_action,
                turns["home"].candidate_action,
            }
        )
        == 4
    )


def test_bounded_asr_repair_and_optional_model_recovery_keep_closed_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = _semantic_context()
    assert (
        normalize_contextual_asr_text("v a la pelota laranja", context)
        == "ve a la pelota naranja"
    )
    assert (
        normalize_contextual_asr_text("vea la taza laranja", context)
        == "vea la taza laranja"
    )

    interpreter = SemanticInterpreter(
        configured_backend="cloud_gemini",
        gemini_api_key="configured-for-test",
        local_endpoint="http://127.0.0.1:8080/v1/chat/completions",
        cloud_min_interval_seconds=0.0,
    )
    local_candidate = interpreter._rules_candidate(
        "acercate a la botella verde", language="es"
    )
    local_candidate["source"] = "local_model"
    monkeypatch.setattr(
        interpreter,
        "_local_model_candidate",
        lambda *_args, **_kwargs: copy.deepcopy(local_candidate),
    )
    monkeypatch.setattr(
        interpreter,
        "_cloud_gemini_candidate",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("cloud should not run")
        ),
    )
    local = interpreter.interpret(
        "quiero una aproximacion al recipiente esmeralda",
        schema=SCHEMA,
        semantic_context=context,
    )
    assert local.provider["active_backend"] == "local_model"
    assert local.provider["cloud"]["attempted"] is False

    cloud_candidate = interpreter._rules_candidate(
        "inspecciona la botella verde", language="es"
    )
    cloud_candidate["source"] = "api_model"
    monkeypatch.setattr(
        interpreter,
        "_local_model_candidate",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            LocalSemanticInterpreterError("offline")
        ),
    )
    monkeypatch.setattr(
        interpreter,
        "_cloud_gemini_candidate",
        lambda *_args, **_kwargs: copy.deepcopy(cloud_candidate),
    )
    cloud = interpreter.interpret(
        "haz una observacion del recipiente esmeralda",
        schema=SCHEMA,
        semantic_context=context,
    )
    assert cloud.provider["active_backend"] == "cloud_gemini"
    assert cloud.candidate["safety"]["may_publish_ros"] is False
    assert cloud.candidate["safety"]["may_call_task_manager"] is False


def test_guided_route_continue_and_cancel_remain_actionable_after_runtime_sync() -> (
    None
):
    manager = _manager(
        {"available": True, "semantic_available": True, "detections": []}
    )
    session_id = "guided-cross-layer"
    manager.process_turn("inicia la ruta guiada de objetos", session_id=session_id)
    manager.sync_runtime_state(
        session_id,
        {
            "available": True,
            "phase": "awaiting_choice",
            "action": "guided_demo_route",
            "extra": {
                "guided_route_active": True,
                "guided_route_id": "guided_objects",
                "guided_route_index": 0,
                "guided_route_total": 4,
                "guided_object_class": "bottle",
                "guided_target_label": "Botella verde",
            },
        },
    )

    continued = manager.process_turn("continua", session_id=session_id)
    cancelled = manager.process_turn(
        "cancela la demostracion", session_id=session_id, runtime_action_active=True
    )

    assert continued.command["action"] is CommandAction.CONTINUE_GUIDED_ROUTE
    assert continued.execution_ready is True
    assert cancelled.runtime_cancel_requested is True
    assert cancelled.spoken_response.strip()


def test_inventory_reports_natural_relative_facts_and_photo_differs_from_inspection() -> (
    None
):
    _definition, _stations, interactables, _obstacles = scenario_visual_catalog(
        "lab_interaction"
    )
    bottle = {"bottle_green": interactables["bottle_green"]}
    detection = build_detection_inventory(
        bottle, robot_x_m=0.0, robot_y_m=0.0, robot_yaw_deg=90.0, max_range_m=100.0
    )[0]
    payload = {
        "source": "simulated_orbital_camera_ground_truth",
        "available": True,
        "scan_origin": {"x_m": 0.0, "y_m": 0.0, "yaw_deg": 90.0},
        "detections": [
            {
                **detection.to_dict(),
                "validated": True,
                "semantic_validated": True,
                "localized": True,
                "motion_target_ready": True,
                "observed_in_current_frame": True,
                "evidence": {"kind": "simulation_catalog", "yolo_inference": False},
            }
        ],
    }
    normalized = normalize_inventory(payload, target_mode="SIMULATION")
    item = normalized["detections"][0]
    manager = _manager(normalized)
    inventory = manager.process_turn("que objetos ves", session_id="relative-inventory")
    photo = manager.process_turn(
        "haz una foto de la botella verde", session_id="relative-photo"
    )
    inspect = manager.process_turn(
        "inspecciona la botella verde", session_id="relative-inspect"
    )

    assert item["relative_position"] in {"left", "right", "ahead", "behind"}
    assert "botella verde" in inventory.spoken_response.lower()
    assert "bottle_green" not in inventory.spoken_response
    assert photo.candidate_command_text != inspect.candidate_command_text
    assert "acercare" in photo.spoken_response.lower()
    inspection_response = inspect.spoken_response.lower()
    assert "observare de frente" in inspection_response
    assert "te contare lo que encuentre" in inspection_response
    assert "foto" not in inspection_response


def test_release_is_controlled_in_simulation_and_arm_never_routes_to_hardware(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = RuleIntentParser().parse("deja la botella verde")

    assert release.action is CommandAction.GRIPPER_OPEN
    assert release.parameters["release_profile"] == "controlled_place"
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE_FULL_LAB")
    monkeypatch.setenv("TFG_GO2_REAL_ARM_ENABLE", "1")
    assert _real_arm_enabled() is False
