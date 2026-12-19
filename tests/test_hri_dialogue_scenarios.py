from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from tests.asgi_client import ASGISyncClient as TestClient  # noqa: E402
from voice_gateway.app import create_app  # noqa: E402
from voice_gateway.config import get_settings  # noqa: E402


def build_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    hardware: bool = False,
) -> TestClient:
    monkeypatch.setenv("TFG_TARGET_MODE", "HARDWARE" if hardware else "SIMULATION")
    monkeypatch.setenv("TFG_GO2_REAL_MOTION_ENABLE", "0")
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
        activity_recent_limit=10,
    )
    return TestClient(create_app(settings))


def dialogue(client: TestClient, text: str, session_id: str) -> dict[str, object]:
    response = client.post(
        "/api/dialogue-turn",
        json={"text": text, "session_id": session_id},
    )
    assert response.status_code == 200
    return response.json()


def preview(client: TestClient, text: str) -> dict[str, object]:
    response = client.post("/api/preview-command", json={"text": text})
    assert response.status_code == 200
    return response.json()


def test_non_expert_user_can_ask_capabilities_and_get_safe_options(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    payload = dialogue(client, "que puedes hacer", "capabilities-flow")

    assert payload["formal_state"] == "asking_goal"
    assert payload["graph_node"] == "free_conversation"
    assert payload["blocked"] is False
    assert payload["command"] is None
    assert "mira alrededor" in payload["suggested_replies"]
    assert "robot, explora el laboratorio" in payload["suggested_replies"]
    assert "inicia la ruta guiada de objetos" in payload["suggested_replies"]

    for phrase in ("ayuda", "no se que hacer", "que puedo decirte"):
        help_payload = dialogue(
            client,
            phrase,
            f"capabilities-flow-{phrase.replace(' ', '-')}",
        )
        assert help_payload["formal_state"] == "asking_goal"
        assert help_payload["graph_node"] == "free_conversation"
        assert help_payload["blocked"] is False
        assert help_payload["command"] is None
        assert "mira alrededor" in help_payload["suggested_replies"]


def test_bottle_flow_keeps_context_and_blocks_followup_push(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    first = dialogue(client, "robot, busca la botella verde", "bottle-flow")
    assert first["object_class"] == "bottle"
    assert first["formal_state"] == "object_reached"
    assert first["blocked"] is False
    assert first["semantic_frame"]["router"] == "closed_graph_orchestrator"
    assert first["semantic_frame"]["intent_type"] == "object_interaction"
    assert first["semantic_frame"]["object_color"] == "verde"
    assert first["semantic_frame"]["external_model"] == "disabled"
    assert first["active_task"]["object_class"] == "bottle"
    assert first["active_task"]["object_descriptor"] == "botella verde"

    followup = dialogue(client, "empujala", "bottle-flow")
    assert followup["object_class"] == "bottle"
    assert followup["object_descriptor"] == "botella verde"
    assert followup["formal_state"] == "blocked_by_safety"
    assert followup["blocked"] is True
    assert followup["candidate_action"] == "push"
    assert followup["command"] is None
    assert followup["active_task"]["status"] == "blocked"
    assert followup["active_task"]["id"] == first["active_task"]["id"]
    assert followup["semantic_frame"]["requested_action"] == "push"
    assert followup["semantic_frame"]["contact_required"] is True
    assert (
        followup["semantic_frame"]["execution_contract"] == "blocked_by_graph_or_safety"
    )

    alternatives = dialogue(client, "que alternativas seguras tengo", "bottle-flow")
    assert alternatives["object_class"] == "bottle"
    assert alternatives["object_descriptor"] == "botella verde"
    assert alternatives["formal_state"] == "suggesting_affordances"
    assert alternatives["blocked"] is False
    assert alternatives["active_task"]["id"] == first["active_task"]["id"]
    assert {item["id"] for item in alternatives["next_step_options"]} >= {
        "take_snapshot",
        "report_status",
    }


def test_ball_flow_converts_followup_push_to_bounded_candidate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    first = dialogue(client, "robot, busca la pelota naranja", "ball-flow")
    assert first["object_class"] == "ball"
    assert first["blocked"] is False

    followup = dialogue(client, "empujala", "ball-flow")
    assert followup["object_class"] == "ball"
    assert followup["formal_state"] == "confirming_action"
    assert followup["candidate_command_text"] == "robot, empuja la pelota naranja"
    assert followup["command"]["action"] == "push_object"
    assert followup["safety"]["allowed"] is True
    assert followup["semantic_frame"]["motion_required"] is True
    assert (
        followup["semantic_frame"]["execution_contract"]
        == "confirmation_required_before_execution"
    )
    assert followup["active_task"]["status"] in {"ready", "awaiting_confirmation"}
    assert {item["id"] for item in followup["next_step_options"]} >= {
        "confirm_execute",
        "cancel",
    }


def test_soft_object_is_portable_demo_object_with_bounded_push_candidate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    first = dialogue(client, "robot, busca el cubo blando", "soft-object-flow")
    assert first["object_class"] == "soft_object"
    assert first["blocked"] is False
    assert "push_object" in first["object_allowed_actions"]

    followup = dialogue(client, "empujalo", "soft-object-flow")
    assert followup["object_class"] == "soft_object"
    assert followup["formal_state"] == "confirming_action"
    assert followup["candidate_action"] == "push"
    assert followup["candidate_command_text"] == "robot, empuja el objeto blando"
    assert followup["command"]["action"] == "push_object"
    assert followup["safety"]["allowed"] is True
    assert followup["semantic_frame"]["motion_required"] is True
    assert followup["semantic_frame"]["contact_required"] is True


def test_marker_and_person_are_conservative_by_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    marker = dialogue(client, "robot, toca la etiqueta 32", "marker-flow")
    assert marker["object_class"] == "marker"
    assert marker["formal_state"] == "blocked_by_safety"
    assert marker["blocked"] is True
    assert "take_snapshot" in marker["object_allowed_actions"]

    person = dialogue(client, "robot, saca foto a la persona", "person-flow")
    assert person["object_class"] == "person"
    assert person["formal_state"] == "blocked_by_safety"
    assert person["blocked"] is True
    assert "consentimiento" in person["reason"].lower()
    option_commands = {
        item["id"]: item["command_text"] for item in person["next_step_options"]
    }
    assert option_commands["take_snapshot_with_permission"] == (
        "la persona ha dado permiso"
    )

    consent = dialogue(client, "la persona ha dado permiso", "person-flow")
    assert consent["object_class"] == "person"
    assert consent["formal_state"] == "task_completed"
    assert consent["candidate_action"] == "take_snapshot"
    assert consent["command"]["action"] == "take_snapshot"
    assert "take_snapshot_with_permission" in consent["object_allowed_actions"]
    assert "take_snapshot" not in consent["object_allowed_actions"]
    assert consent["semantic_frame"]["intent_type"] == "object_interaction"
    assert consent["semantic_frame"]["perception_required"] is True
    assert consent["semantic_frame"]["contact_required"] is False


def test_semantic_zones_are_destinations_not_manipulable_objects(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    charge = dialogue(client, "que hago en la zona de carga", "zone-flow")
    assert charge["object_class"] == "charging_station"
    assert charge["formal_state"] == "suggesting_affordances"
    assert "go_to_charging_station" in charge["object_allowed_actions"]
    assert "push" in charge["object_blocked_actions"]

    safe = dialogue(client, "robot, ve a la zona segura", "safe-flow")
    assert safe["object_class"] == "safe_zone"
    assert "return_home" in safe["object_allowed_actions"]
    assert safe["blocked"] is False
    assert safe["candidate_command_text"] == "robot, ve a la zona segura"
    assert safe["command"]["action"] == "go_to_pose"
    assert safe["command"]["parameters"]["location_name"] == "safe_zone"

    safe_inspection = dialogue(
        client, "robot, inspecciona la zona segura", "safe-inspection-flow"
    )
    assert safe_inspection["object_class"] == "safe_zone"
    assert safe_inspection["blocked"] is False
    assert safe_inspection["candidate_action"] == "inspect"
    # A semantic zone is observed read-only; object inspection remains distinct.
    assert safe_inspection["command"]["action"] == "take_snapshot"


def test_unknown_object_contact_stays_blocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    payload = dialogue(client, "robot, empuja el objeto raro", "unknown-flow")

    assert payload["object_class"] == "unknown"
    assert payload["formal_state"] == "blocked_by_safety"
    assert payload["blocked"] is True
    assert payload["candidate_action"] == "push"
    assert payload["command"] is None


@pytest.mark.parametrize(
    ("phrase", "candidate_action"),
    (
        ("robot, sigue la botella verde", "follow"),
        ("robot, lleva la botella verde", "carry"),
    ),
)
def test_resolved_object_actions_require_an_explicit_graph_affordance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    phrase: str,
    candidate_action: str,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    payload = dialogue(client, phrase, f"closed-affordance-{candidate_action}")

    assert payload["object_class"] == "bottle"
    assert payload["formal_state"] == "blocked_by_safety"
    assert payload["blocked"] is True
    assert payload["candidate_action"] == candidate_action
    assert payload["command"] is None


def test_canonical_allow_does_not_override_an_exact_graph_denial(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    button = dialogue(client, "robot, pulsa el boton", "known-button-affordance")
    assert button["object_class"] == "button"
    assert button["blocked"] is False
    assert button["command"]["action"] == "press_button"
    assert "press_unknown_system" in button["object_blocked_actions"]

    kick = dialogue(client, "robot, patea el objeto blando", "exact-kick-denial")
    assert kick["object_class"] == "soft_object"
    assert "push_object" in kick["object_allowed_actions"]
    assert "kick" in kick["object_blocked_actions"]
    assert kick["blocked"] is True
    assert kick["command"] is None


def test_tool_object_is_inspection_first_and_contact_blocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    grab = dialogue(client, "robot, coge el destornillador", "tool-flow")
    assert grab["object_class"] == "tool"
    assert grab["formal_state"] == "blocked_by_safety"
    assert grab["blocked"] is True
    assert grab["candidate_action"] == "hold"
    assert "grasp_unless_tool_validated" in grab["object_blocked_actions"]
    assert "take_snapshot" in grab["object_allowed_actions"]

    inspect = dialogue(client, "robot, inspecciona la herramienta", "tool-flow")
    assert inspect["object_class"] == "tool"
    assert inspect["formal_state"] == "confirming_action"
    assert inspect["command"]["action"] == "inspect"
    assert inspect["semantic_frame"]["perception_required"] is True
    assert inspect["semantic_frame"]["contact_required"] is False


def test_spillable_cup_blocks_push_but_allows_snapshot_inspection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    push = dialogue(client, "robot, empuja el vaso rojo", "cup-flow")
    assert push["object_class"] == "cup"
    assert push["formal_state"] == "blocked_by_safety"
    assert push["blocked"] is True
    assert push["candidate_action"] == "push"
    assert push["command"] is None
    assert "push" in push["object_blocked_actions"]
    assert "take_snapshot" in push["object_allowed_actions"]

    inspect = dialogue(client, "robot, inspecciona el vaso rojo", "cup-flow")
    assert inspect["object_class"] == "cup"
    assert inspect["formal_state"] == "confirming_action"
    assert inspect["command"]["action"] == "inspect"
    assert inspect["semantic_frame"]["perception_required"] is True
    assert inspect["semantic_frame"]["contact_required"] is False


def test_tray_is_unstable_load_until_d1_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    carry = dialogue(client, "robot, lleva la bandeja", "tray-flow")
    assert carry["object_class"] == "tray"
    assert carry["formal_state"] == "blocked_by_safety"
    assert carry["blocked"] is True
    assert carry["candidate_action"] == "carry"
    assert carry["command"] is None
    assert "carry_until_d1_validated" in carry["object_blocked_actions"]
    assert "hold_if_d1_validated" in carry["object_allowed_actions"]

    inspect = dialogue(client, "robot, inspecciona la bandeja", "tray-flow")
    assert inspect["object_class"] == "tray"
    assert inspect["formal_state"] == "confirming_action"
    assert inspect["command"]["action"] == "inspect"


def test_cone_is_simple_reference_object_not_pushable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    inspect = dialogue(client, "robot, inspecciona el cono naranja", "cone-flow")
    assert inspect["object_class"] == "cone"
    assert inspect["formal_state"] == "confirming_action"
    assert inspect["command"]["action"] == "inspect"
    assert "ask_for_marker" in inspect["object_allowed_actions"]

    push = dialogue(client, "robot, empuja el cono", "cone-flow")
    assert push["object_class"] == "cone"
    assert push["formal_state"] == "blocked_by_safety"
    assert push["blocked"] is True
    assert push["command"] is None
    assert "push" in push["object_blocked_actions"]


def test_ambiguous_reference_requests_clarification_before_action(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    payload = dialogue(client, "robot, haz algo con eso", "ambiguous-flow")

    assert payload["object_class"] == "unknown"
    assert payload["formal_state"] == "clarifying_object"
    assert payload["blocked"] is True
    assert payload["active_task"]["status"] == "blocked"
    assert payload["active_task"]["object_descriptor"] == "referencia ambigua"
    assert payload["semantic_frame"]["intent_type"] == "object_interaction"
    assert (
        payload["semantic_frame"]["execution_contract"] == "blocked_by_graph_or_safety"
    )
    assert "take_snapshot" in payload["object_allowed_actions"]
    assert "ask_for_marker" in payload["object_allowed_actions"]
    assert {item["id"] for item in payload["next_step_options"]} >= {
        "take_snapshot",
        "ask_for_marker",
        "cancel",
    }


def test_hardware_safe_profile_recommends_observability_not_navigation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch, hardware=True)

    recommendation = dialogue(client, "recomiendame una tarea", "hardware-flow")
    assert recommendation["command"] is None
    assert "laboratorio real seguro" in recommendation["spoken_response"].lower()
    assert "robot, captura camara externa" in recommendation["suggested_replies"]
    assert "robot, inspecciona el cono naranja" in recommendation["suggested_replies"]
    assert "robot, explora el laboratorio" not in recommendation["suggested_replies"]

    micro = preview(client, "robot, avanza 20 centimetros")
    assert micro["command"]["action"] == "move_forward"
    assert micro["safety"]["allowed"] is False


def test_closed_contingencies_keep_dialogue_safe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = build_client(tmp_path, monkeypatch)

    missing_marker = dialogue(client, "no veo el marcador", "contingency-flow")
    assert missing_marker["contingency"] == "marker_not_visible"
    assert missing_marker["formal_state"] == "clarifying_object"
    assert missing_marker["blocked"] is True
    assert "take_snapshot" in missing_marker["object_allowed_actions"]
    assert "approach_marker" in missing_marker["object_blocked_actions"]

    occupied = dialogue(client, "hay una persona en medio", "contingency-flow")
    assert occupied["contingency"] == "zone_occupied"
    assert occupied["formal_state"] == "blocked_by_safety"
    assert occupied["blocked"] is True
    assert "stop" in occupied["suggested_replies"]
    assert "go_to_pose" in occupied["object_blocked_actions"]

    fallen = dialogue(client, "la botella se ha caido", "contingency-flow")
    assert fallen["contingency"] == "object_fallen"
    assert fallen["formal_state"] == "blocked_by_safety"
    assert fallen["blocked"] is True
    assert "take_snapshot" in fallen["suggested_replies"]
    assert "move_forward" in fallen["object_blocked_actions"]

    spill = dialogue(client, "hay liquido en la ruta", "contingency-flow")
    assert spill["contingency"] == "spill_risk"
    assert spill["formal_state"] == "blocked_by_safety"
    assert spill["blocked"] is True
    assert "stop" in spill["suggested_replies"]
    assert "go_to_pose" in spill["object_blocked_actions"]

    discomfort = dialogue(client, "demasiado cerca", "contingency-flow")
    assert discomfort["contingency"] == "emergency_or_user_discomfort"
    assert discomfort["formal_state"] == "emergency_stopped"
    assert discomfort["blocked"] is True
    assert discomfort["command"] is None
    assert discomfort["safety_lock"] == "emergency_or_user_discomfort"

    blocked_motion = dialogue(
        client, "robot, avanza 20 centimetros", "contingency-flow"
    )
    assert blocked_motion["formal_state"] == "emergency_stopped"
    assert blocked_motion["blocked"] is True
    assert blocked_motion["command"] is None
    assert blocked_motion["safety_lock"] == "emergency_or_user_discomfort"
    assert blocked_motion["active_task"]["status"] == "emergency_locked"
    assert "reinicia conversacion" in blocked_motion["suggested_replies"]
    assert {item["id"] for item in blocked_motion["next_step_options"]} == {
        "report_status",
        "stop",
        "dialogue_reset",
        "cancel",
    }

    alternatives = dialogue(
        client, "que alternativas seguras tengo", "contingency-flow"
    )
    assert alternatives["formal_state"] == "emergency_stopped"
    assert alternatives["blocked"] is False
    assert alternatives["safety_lock"] == "emergency_or_user_discomfort"
    assert {item["id"] for item in alternatives["next_step_options"]} == {
        "report_status",
        "stop",
        "dialogue_reset",
        "cancel",
    }

    status = dialogue(client, "robot, estado", "contingency-flow")
    assert status["formal_state"] == "emergency_stopped"
    assert status["blocked"] is False
    assert status["candidate_action"] == "report_status"
    assert status["command"]["action"] == "report_status"
    assert status["safety_lock"] == "emergency_or_user_discomfort"

    reset = client.post(
        "/api/dialogue-reset", params={"session_id": "contingency-flow"}
    )
    assert reset.status_code == 200
    assert reset.json()["formal_state"] == "asking_goal"
    assert reset.json()["safety_lock"] is None
