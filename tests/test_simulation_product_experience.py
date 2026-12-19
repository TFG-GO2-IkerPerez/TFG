"""Product-level contracts for the fluent simulation experience."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import time

import pytest

from mock_hw.environment_discovery import discovery_inventory_for_scenario
from mock_hw.action_state import action_state_payload, normalize_action_phase
from mock_hw.simulation_interaction import (
    interaction_duration_s,
    simulation_interaction_frame,
)
from mock_hw import turtlebot_sim_adapter as sim_adapter
from voice_gateway.app import _runtime_feedback_for_execution


REQUIRED_DISCOVERY_CLASSES = {
    "ball",
    "bottle",
    "box",
    "button",
    "chair",
    "cup",
    "person",
}


class _PublishedMessages:
    def __init__(self) -> None:
        self.payloads: list[dict[str, object]] = []

    def publish(self, message: object) -> None:
        self.payloads.append(json.loads(str(message.data)))


class _StringMessage:
    def __init__(self) -> None:
        self.data = ""


class _RgbImage:
    def __init__(self, pixels: bytes = b"\x10\x20\x30\x40\x50\x60") -> None:
        self.width = 2
        self.height = 1
        self.encoding = "rgb8"
        self.data = pixels


def test_lab_discovery_always_contains_the_core_product_objects(monkeypatch) -> None:
    # Even a caller asking for a one-object scene must not remove the product's
    # core discovery set. A few boundary-style seeds exercise placement/order.
    monkeypatch.setenv("TFG_DISCOVERY_MIN_OBJECTS", "1")
    monkeypatch.setenv("TFG_DISCOVERY_MAX_OBJECTS", "1")

    for seed in (0, 1, 42, -1, 2**31 - 1):
        monkeypatch.setenv("TFG_DISCOVERY_SEED", str(seed))
        inventory = discovery_inventory_for_scenario("lab_discovery")
        observed = {item["object_class"] for item in inventory["detections"]}

        assert REQUIRED_DISCOVERY_CLASSES <= observed, (seed, observed)


def test_lab_discovery_publishes_orbital_camera_as_primary_without_base_turn(
    monkeypatch,
) -> None:
    # Unit tests run without sourced ROS message packages, so the adapter's
    # optional import does not define String. Inject the transport shell only.
    monkeypatch.setattr(sim_adapter, "String", _StringMessage, raising=False)
    publisher = _PublishedMessages()
    subject = SimpleNamespace(
        scenario_name="lab_discovery",
        object_runtime={},
        discovery_scan_complete=True,
        discovery_pub=publisher,
        status={},
        _discovery_entity_overrides=lambda: {},
        _next_discovery_inventory_revision=lambda: ("2026-07-17T10:00:00.000001+00:00"),
    )

    inventory = sim_adapter.TurtleBotHriAdapter._publish_discovery_inventory(subject)

    published_inventory = json.loads(json.dumps(inventory))
    assert publisher.payloads == [published_inventory]
    assert inventory["available"] is True
    assert inventory["camera"] == {
        "primary": "external_orbital",
        "robot_camera_role": "auxiliary",
        "base_rotation_required": False,
    }


@pytest.mark.parametrize(
    ("action", "evidence_fraction", "evidence_field"),
    (
        ("push_object", 0.50, "object_translation_progress"),
        ("grasp_object", 0.65, "object_lift_m"),
        ("press_button", 0.46, "button_depression_m"),
    ),
)
def test_product_interactions_emit_visible_evidence_before_completion(
    action: str,
    evidence_fraction: float,
    evidence_field: str,
) -> None:
    duration = interaction_duration_s(action)
    start = simulation_interaction_frame(action, 0.0)
    evidence = simulation_interaction_frame(action, duration * evidence_fraction)
    completed = simulation_interaction_frame(action, duration)

    assert start.phase == "reaching"
    assert start.complete is False
    assert evidence.phase not in {"reaching", "complete"}
    assert evidence.complete is False
    assert getattr(evidence, evidence_field) > 0.0
    assert completed.phase == "complete"
    assert completed.complete is True


def test_action_state_preserves_visible_interaction_phases_until_completion() -> None:
    phases = (
        "observing",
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
    )

    for phase in phases:
        assert normalize_action_phase(phase) == phase
        state = action_state_payload(
            action_id="sim-test",
            action="push_object",
            target="task",
            phase=phase,
            message="interaction",
        )
        assert state["phase"] == phase
        assert state["can_accept_normal_command"] is False

    assert normalize_action_phase("not-a-real-phase") == "failed"


@pytest.mark.parametrize(
    ("live_orbital", "expected_source"),
    (
        (True, "gazebo_orbital_camera"),
        (False, None),
    ),
)
def test_snapshot_requires_a_real_orbital_frame_instead_of_faking_evidence(
    tmp_path: Path,
    live_orbital: bool,
    expected_source: str,
) -> None:
    live_image = _RgbImage()

    def render_fallback(_camera: str) -> _RgbImage:
        raise AssertionError("external snapshots must never use a synthetic fallback")

    subject = SimpleNamespace(
        latest_orbital_image=live_image if live_orbital else None,
        latest_orbital_image_received_at=time.monotonic() if live_orbital else 0.0,
        snapshot_root=tmp_path,
        frame_sequence=7,
        _render_camera_image=render_fallback,
    )

    snapshot = sim_adapter.TurtleBotHriAdapter._save_snapshot(subject, "external")

    if expected_source is None:
        assert snapshot is None
        assert list(tmp_path.iterdir()) == []
        return
    assert snapshot is not None
    assert snapshot["camera"] == "external"
    assert snapshot["source"] == expected_source
    destination = Path(str(snapshot["path"]))
    assert destination.parent == tmp_path
    assert destination.read_bytes().startswith(b"P6\n2 1\n255\n")
    assert destination.stat().st_size > len(b"P6\n2 1\n255\n")


@pytest.mark.parametrize("live_front", (True, False))
def test_front_snapshot_requires_the_real_go2_gazebo_camera(
    tmp_path: Path,
    live_front: bool,
) -> None:
    live_image = _RgbImage(b"\x60\x50\x40\x30\x20\x10")
    subject = SimpleNamespace(
        latest_front_image=live_image if live_front else None,
        latest_front_image_received_at=time.monotonic() if live_front else 0.0,
        snapshot_root=tmp_path,
        frame_sequence=8,
    )

    snapshot = sim_adapter.TurtleBotHriAdapter._save_snapshot(subject, "front")

    if not live_front:
        assert snapshot is None
        assert list(tmp_path.iterdir()) == []
        return
    assert snapshot is not None
    assert snapshot["camera"] == "front"
    assert snapshot["source"] == "gazebo_go2_front_camera"
    assert Path(str(snapshot["path"])).read_bytes().startswith(b"P6\n2 1\n255\n")


@pytest.mark.parametrize(
    ("action", "object_class"),
    (
        ("push_object", "ball"),
        ("grasp_object", "bottle"),
        ("press_button", "button"),
    ),
)
def test_public_labels_and_phrases_hide_discovery_object_ids(
    monkeypatch,
    action: str,
    object_class: str,
) -> None:
    monkeypatch.setenv("TFG_DISCOVERY_SEED", "42")
    detections = discovery_inventory_for_scenario("lab_discovery")["detections"]
    detection = next(
        item for item in detections if item["object_class"] == object_class
    )
    object_id = str(detection["object_id"])
    label = str(detection["label"])
    parameters = {
        "object_id": object_id,
        "target_name": object_id,
        "object_class": object_class,
        "color": detection["color"],
    }
    public_texts = {
        "catalog label": label,
        "action acceptance": sim_adapter.action_acceptance_message(action, parameters),
        "gateway acknowledgement": str(
            _runtime_feedback_for_execution(
                {
                    "command": {"action": action, "parameters": parameters},
                    "outcome": {"executed": True},
                }
            )["initial_spoken_response"]
        ),
    }
    technical_forms = {
        object_id.lower(),
        object_id.lower().replace("_", " "),
    }

    for surface, text in public_texts.items():
        lowered = text.lower()
        leaked = sorted(form for form in technical_forms if form in lowered)
        assert (
            not leaked
        ), f"{surface} exposed technical object ID {object_id!r}: {text!r}"


def _interaction_subject(action: str, *, start_z_m: float = 0.0) -> SimpleNamespace:
    runtime = {
        "x_m": 1.0,
        "y_m": 0.5,
        "z_offset_m": start_z_m,
        "held": action == "release_object",
        "interaction_state": "interaction_in_progress",
    }
    completed: list[str] = []
    synced: list[str] = []
    plunger_synced: list[str] = []
    published: list[str] = []
    action_states: list[str] = []
    zero_twists: list[str] = []
    animation: dict[str, object] = {
        "action": action,
        "object_key": "ball_orange",
        "started_at": 100.0,
        "start_x_m": 1.0,
        "start_y_m": 0.5,
        "push_dx_m": 0.42,
        "push_dy_m": 0.0,
        "last_phase": "accepted",
    }
    if action == "release_object":
        animation.update({"start_z_m": start_z_m, "completion_action": "gripper_open"})
    subject = SimpleNamespace(
        interaction_animation=animation,
        object_runtime={"ball_orange": runtime},
        arm_state={
            "pose": "carry" if action == "release_object" else "ready",
            "gripper": "closed" if action == "release_object" else "open",
            "held_object": "ball_orange" if action == "release_object" else None,
        },
        vision_state={},
        status={"mode": "simulated_interaction"},
        gazebo_entity_updates={"available": True},
        button_depression_m=0.0,
        current_pose=None,
        current_yaw=None,
        interaction_approach=None,
        pending_task=None,
        interaction_generation=0,
        guided_route_active=False,
        guided_continue_pending=False,
        _held_world_pose=lambda: (1.15, 0.5, 0.48),
        _sync_gazebo_object=synced.append,
        _sync_gazebo_button_plunger=plunger_synced.append,
        _publish_zero_twist=lambda: zero_twists.append("zero"),
        _set_action_state=lambda phase, *_args, **_kwargs: action_states.append(phase),
        _publish_discovery_inventory=lambda **_kwargs: published.append("inventory"),
        _publish_orbital_perception=lambda: published.append("inventory"),
        _complete_action=completed.append,
        _publish_dynamic_outputs=lambda: published.append("dynamic"),
        _publish_status=lambda: published.append("status"),
        _test_completed=completed,
        _test_synced=synced,
        _test_published=published,
        _test_action_states=action_states,
        _test_zero_twists=zero_twists,
    )
    subject._interaction_body_contact_verified = lambda animation: (
        sim_adapter.TurtleBotHriAdapter._interaction_body_contact_verified(
            subject, animation
        )
    )
    subject._cancel_interaction_animation = lambda: (
        sim_adapter.TurtleBotHriAdapter._cancel_interaction_animation(subject)
    )
    subject._fail_interaction_animation = lambda message, reason: (
        sim_adapter.TurtleBotHriAdapter._fail_interaction_animation(
            subject, message, reason
        )
    )
    return subject


def test_adapter_pushes_object_before_releasing_runtime_for_next_command(
    monkeypatch,
) -> None:
    subject = _interaction_subject("push_object")
    duration = interaction_duration_s("push_object")

    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: 100.0 + duration * 0.5)
    sim_adapter.TurtleBotHriAdapter._tick_interaction_animation(subject)
    halfway_x = subject.object_runtime["ball_orange"]["x_m"]

    assert 1.0 < halfway_x < 1.42
    assert subject.interaction_animation is not None
    assert subject._test_completed == []
    assert subject.status["interaction_evidence"]["phase"] == "pushing"

    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: 100.0 + duration)
    sim_adapter.TurtleBotHriAdapter._tick_interaction_animation(subject)

    assert subject.object_runtime["ball_orange"]["x_m"] == pytest.approx(1.42)
    assert subject.interaction_animation is None
    assert subject.status["mode"] == "ready"
    assert subject._test_completed == ["push_object"]
    assert subject._test_published[-3:] == ["inventory", "dynamic", "status"]


def test_push_keeps_verified_body_contact_after_minimal_odometry_drift(
    monkeypatch,
) -> None:
    subject = _interaction_subject("push_object")
    subject.current_pose = (0.56, 0.5)
    subject.current_yaw = 0.0
    subject.interaction_animation.update(
        {
            "contact_distance_m": 0.44,
            "contact_reach_m": 0.42,
            "requires_verified_contact": True,
        }
    )
    duration = interaction_duration_s("push_object")

    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: 100.0 + duration * 0.5)
    sim_adapter.TurtleBotHriAdapter._tick_interaction_animation(subject)

    assert subject.status["interaction_proximity"]["verified"] is True
    assert subject.status["interaction_proximity"]["distance_m"] == pytest.approx(0.44)
    assert subject.interaction_animation is not None

    # A post-stop odometry sample can drift a few centimetres without meaning
    # that the base has materially separated from the contact target.
    subject._publish_zero_twist()
    subject.current_pose = (0.54, 0.5)
    sim_adapter.TurtleBotHriAdapter._tick_interaction_animation(subject)

    assert subject._test_zero_twists == ["zero"]
    assert subject.status["interaction_proximity"]["verified"] is True
    assert subject.interaction_animation is not None
    assert subject.status["mode"] == "simulated_interaction"


def test_push_fails_when_odometry_shows_material_body_target_separation(
    monkeypatch,
) -> None:
    subject = _interaction_subject("push_object")
    subject.current_pose = (0.56, 0.5)
    subject.current_yaw = 0.0
    subject.interaction_animation.update(
        {
            "contact_distance_m": 0.44,
            "contact_reach_m": 0.42,
            "requires_verified_contact": True,
        }
    )
    duration = interaction_duration_s("push_object")

    subject.current_pose = (0.10, 0.5)
    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: 100.0 + duration * 0.5)
    sim_adapter.TurtleBotHriAdapter._tick_interaction_animation(subject)

    assert subject.interaction_animation is None
    assert subject.status["mode"] == "interaction_failed"
    assert (
        subject.status["interaction_evidence"]["failure_reason"] == "body_contact_lost"
    )
    assert subject.status["interaction_proximity"]["verified"] is False
    assert subject._test_action_states[-1] == "failed"


def test_snapshot_camera_selector_is_not_treated_as_an_object_target() -> None:
    assert (
        sim_adapter._snapshot_requests_object(
            {"camera": "external", "target_name": "camara externa"}
        )
        is False
    )
    assert (
        sim_adapter._snapshot_requests_object(
            {
                "camera": "front",
                "target_name": "botella verde",
                "object_class": "bottle",
            }
        )
        is True
    )


@pytest.mark.parametrize(
    ("target", "expected", "suggestion"),
    (
        ("ball_orange", "la pelota naranja", "empuje suave"),
        ("green_bottle", "la botella verde", "cogerla"),
        ("blue_box", "la caja azul", "inspeccionarla"),
        ("button_red", "el boton rojo", "pulsarlo"),
    ),
)
def test_visual_target_completion_is_natural_and_actionable(
    target: str,
    expected: str,
    suggestion: str,
) -> None:
    message = sim_adapter._visual_target_completion_message(target)
    lowered = message.lower()

    assert expected in lowered
    assert suggestion in lowered
    assert "he encontrado" in lowered
    assert not any(
        token in lowered
        for token in (
            "mock",
            "simulacion",
            "nav2",
            "percepcion real pendiente",
            "360",
            "backend",
        )
    )


def test_exploration_acknowledgement_is_short_and_non_technical() -> None:
    message = sim_adapter.action_acceptance_message("explore_environment", {})

    assert message == "Exploracion real iniciada con inventario orbital."
    assert not any(
        token in message.lower()
        for token in ("360", "giro", "nav2", "mock", "backend", "sin mover")
    )


def test_guided_prompts_speak_only_about_the_robot_and_environment() -> None:
    prompts = [
        str(waypoint.get("guided_prompt") or "")
        for route_name, route in sim_adapter.ROUTES.items()
        if route_name.startswith("guided_")
        for waypoint in route
    ]

    assert prompts
    assert not any(
        token in prompt.lower()
        for prompt in prompts
        for token in ("mock", "nav2", "backend", "ros", "360")
    )


def test_adapter_release_lowers_held_object_then_completes_gripper_command(
    monkeypatch,
) -> None:
    subject = _interaction_subject("release_object", start_z_m=0.48)
    duration = interaction_duration_s("release_object")

    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: 100.0 + duration * 0.4)
    sim_adapter.TurtleBotHriAdapter._tick_interaction_animation(subject)

    assert 0.0 < subject.object_runtime["ball_orange"]["z_offset_m"] < 0.48
    assert subject.arm_state["gripper"] == "closed"
    assert subject._test_completed == []

    monkeypatch.setattr(sim_adapter.time, "monotonic", lambda: 100.0 + duration)
    sim_adapter.TurtleBotHriAdapter._tick_interaction_animation(subject)

    runtime = subject.object_runtime["ball_orange"]
    assert runtime["z_offset_m"] == 0.0
    assert runtime["held"] is False
    assert subject.arm_state["held_object"] is None
    assert subject.arm_state["gripper"] == "open"
    assert subject._test_completed == ["gripper_open"]
