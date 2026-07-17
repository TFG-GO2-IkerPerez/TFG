from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from fastapi import HTTPException

from tests.asgi_client import ASGISyncClient
from voice_gateway.app import _validated_perception_overrides, create_app
from voice_gateway.config import get_settings
from voice_gateway.dialogue_manager import DialogueManager
from voice_gateway.operator_objects import OperatorObjectRegistry
from voice_gateway.perception_events import hardware_inventory_motion_policy
from voice_gateway.perceived_objects import resolve_perceived_object
from voice_gateway.semantic_interpreter import build_semantic_context_snapshot


def _client(tmp_path: Path) -> ASGISyncClient:
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        semantic_interpreter_backend="rules",
        semantic_interpreter_gemini_api_key="",
        semantic_interpreter_local_endpoint="",
        semantic_interpreter_release_tier="unpromoted",
        semantic_interpreter_strict_promotion=False,
        command_log_path=tmp_path / "mock_hw" / "command_log.jsonl",
        activity_root=tmp_path / "voice_gateway_activity",
        diagnostics_root=tmp_path / "diagnostics",
    )
    return ASGISyncClient(create_app(settings))


def _register_ball(client: ASGISyncClient) -> dict[str, object]:
    response = client.post(
        "/api/perception/operator-objects",
        json={
            "object_class": "ball",
            "label": "Pelota de pruebas",
            "color": "orange",
            "aliases": ["balon de espuma", "la pelota manual"],
            "presence_confirmed": True,
        },
    )
    assert response.status_code == 200
    return response.json()


def test_operator_registry_is_volatile_semantic_evidence_without_geometry() -> None:
    registry = OperatorObjectRegistry(max_objects=2)

    item = registry.register(
        object_class="ball",
        label="Pelota de pruebas",
        color="orange",
        aliases=("balon de espuma", "BALON DE ESPUMA"),
        affordances=("inspect_object", "approach_object"),
        risk="low_if_area_clear",
    )

    assert item["object_id"] == "operator_ball_01"
    assert item["semantic_validated"] is True
    assert item["presence_confirmed"] is True
    assert item["localized"] is False
    assert item["validated"] is False
    assert item["motion_target_ready"] is False
    assert item["provenance"] == {
        "kind": "operator_declaration",
        "scope": "semantic_only",
        "persistent": False,
        "spatial_authority": False,
    }
    assert item["aliases"] == ["balon de espuma"]
    assert not {
        "x_m",
        "y_m",
        "z_m",
        "distance_m",
        "bearing_deg",
        "approach_goal",
        "pose",
    }.intersection(item)

    item["provenance"]["spatial_authority"] = True
    assert registry.snapshot()[0]["provenance"]["spatial_authority"] is False


def test_operator_registry_rejects_unbounded_input() -> None:
    registry = OperatorObjectRegistry(max_objects=1)

    with pytest.raises(ValueError, match="maximo 8"):
        registry.register(
            object_class="ball",
            label="Pelota",
            color=None,
            aliases=tuple(f"alias {index}" for index in range(9)),
            affordances=(),
            risk="low",
        )

    registry.register(
        object_class="ball",
        label="Pelota",
        color=None,
        aliases=(),
        affordances=(),
        risk="low",
    )
    with pytest.raises(ValueError, match="completo"):
        registry.register(
            object_class="bottle",
            label="Botella",
            color=None,
            aliases=(),
            affordances=(),
            risk="fragile",
        )


def test_operator_object_api_requires_presence_and_known_graph_class(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)

    missing_confirmation = client.post(
        "/api/perception/operator-objects",
        json={"object_class": "ball", "label": "Pelota"},
    )
    assert missing_confirmation.status_code == 409
    assert missing_confirmation.json()["detail"]["code"] == (
        "operator_object_presence_not_confirmed"
    )

    unknown_class = client.post(
        "/api/perception/operator-objects",
        json={
            "object_class": "teleporter",
            "label": "Objeto inventado",
            "presence_confirmed": True,
        },
    )
    assert unknown_class.status_code == 422
    assert unknown_class.json()["detail"]["code"] == (
        "operator_object_class_not_in_graph"
    )


def test_operator_object_enters_dialogue_context_but_never_motion_authority(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    registered = _register_ball(client)
    item = registered["object"]

    assert registered["boundary"] == {
        "semantic_only": True,
        "persistent": False,
        "may_publish_ros": False,
        "spatial_authority": False,
        "motion_target_ready": False,
    }
    inventory = client.get("/api/perception/inventory").json()["inventory"]
    assert inventory["available"] is False
    assert inventory["semantic_available"] is True
    assert inventory["summary"]["operator_declared_count"] == 1
    assert inventory["summary"]["semantic_validated_count"] == 1
    assert inventory["summary"]["validated_count"] == 0
    assert inventory["summary"]["motion_ready_count"] == 0
    motion_count, motion_reason = hardware_inventory_motion_policy(
        inventory,
        target_mode="HARDWARE_SAFE_LAB",
    )
    assert motion_count == 0
    assert "no esta disponible" in str(motion_reason)
    registry_payload = client.get("/api/perception/operator-objects").json()
    class_catalog = {
        entry["object_class"]: entry for entry in registry_payload["class_catalog"]
    }
    assert class_catalog["ball"]["label"] == "pelota"
    assert class_catalog["ball"]["risk"] == "low_if_area_clear"

    resolution = resolve_perceived_object(
        inventory,
        text="acercate al balon de espuma",
        object_class="ball",
    )
    assert resolution.status == "observed_not_motion_ready"
    assert resolution.selected is not None
    assert resolution.selected["object_id"] == item["object_id"]

    context = build_semantic_context_snapshot(
        graph=client.app.state.assistant_graph,
        inventory=inventory,
        runtime={"phase": "idle", "can_accept_normal_command": True},
        scan_gate={"allowed": False},
        target_mode="HARDWARE",
        deployment_profile="HARDWARE_SAFE_LAB",
    )
    context_item = context["inventory"]["objects"][0]
    assert context["scan"]["inventory_available"] is False
    assert context["inventory"]["available"] is True
    assert context_item["object_id"] == item["object_id"]
    assert context_item["aliases"] == ["balon de espuma", "la pelota manual"]
    assert context_item["motion_target_ready"] is False
    assert "approach" not in context_item["affordances"]
    assert "push" not in context_item["affordances"]

    dialogue = DialogueManager(
        client.app.state.assistant_graph,
        perception_inventory_provider=lambda: inventory,
    )
    turn = dialogue.process_turn("que puedes hacer", session_id="operator-session")
    public_response = turn.spoken_response.lower()
    assert "ahora mismo veo" in public_response
    assert "pelota naranja" in public_response
    assert "delante" not in public_response
    assert "para acercarme necesito verlo mejor" in public_response
    assert "inventario semantico" not in public_response
    assert "localizacion" not in public_response
    assert all("empuja" not in reply for reply in turn.suggested_replies)

    with pytest.raises(HTTPException) as blocked:
        _validated_perception_overrides(
            {"object_id": item["object_id"]},
            inventory,
        )
    assert blocked.value.status_code == 409
    assert blocked.value.detail["code"] == "unvalidated_perception_target"


def test_operator_object_deletion_and_process_restart_remove_declaration(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    object_id = str(_register_ball(client)["object"]["object_id"])

    response = client.delete(f"/api/perception/operator-objects/{object_id}")
    assert response.status_code == 200
    assert response.json()["object"]["object_id"] == object_id
    assert client.get("/api/perception/operator-objects").json()["object_count"] == 0

    missing = client.delete(f"/api/perception/operator-objects/{object_id}")
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "operator_object_not_found"

    restarted_client = _client(tmp_path / "restart")
    assert (
        restarted_client.get("/api/perception/operator-objects").json()["object_count"]
        == 0
    )
